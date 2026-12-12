"""Smart RU / UK / EN text segmenter. No Qt, no Telegram - pure logic.

split_text(text, X, Y) cuts a text into chunks of X..Y words. Boundaries are shifted for meaning:
 * never end a chunk with a preposition / conjunction / particle / article / link word
   (they move to the next chunk);
 * adjective+noun, numeral+noun, number+word, "Name Surname" stay together (morphology via pymorphy3);
 * quotes, brackets, code blocks, links, @mentions, #hashtags, hyphenated words are never torn;
 * punctuation-only tokens stay with the previous word, cuts prefer the place after punctuation / newline;
 * a short tail is merged into the previous chunk (up to Y+1 words); line breaks are preserved.

MANDATORY RULE (hard-coded, no setting can turn it off):
 * the word "я" is never sent alone and a chunk never ENDS with "я" - such a "я" moves to the start of
   the NEXT chunk (i.e. it goes in a new message). The only exception is a "я" that is the very last word of
   the whole text: it is glued to the preceding word(s) so that it is still not alone.
"""
from __future__ import annotations

import bisect
import re
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

import regex

_TOKEN = regex.compile(r"\S+")
try:
    _WORDLIKE = regex.compile(r"[\p{L}\p{N}]|\p{Extended_Pictographic}")
except regex.error:  # very old regex versions
    _WORDLIKE = regex.compile(r"[\p{L}\p{N}]|\p{So}")
_EDGE = regex.compile(r"^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$")
_SENT_END = regex.compile(r"[.!?…]+[\"'»“”’)\]]*$")
_CLAUSE_END = regex.compile(r"[,;:]+[\"'»“”’)\]]*$")
_HAS_DIGIT = regex.compile(r"\p{N}")
_HAS_LETTER = regex.compile(r"\p{L}")
_GRAPHEME = regex.compile(r"\X")
_CYR = regex.compile(r"\p{Cyrillic}")
_LAT = regex.compile(r"\p{Latin}")
_UK_LETTERS = frozenset("їєіґЇЄІҐ")

STOP_RU = frozenset("""в во на и а но не ни с со к ко по за из изо от до у о об обо над под при про для без через
между или либо да что чтобы как если бы ли же даже лишь ведь вот когда пока потому так чем нежели будто словно
хотя""".split())
STOP_UK = frozenset("""в у і й та а але не ні з із зі до на по за від при про для без через між або чи що щоб як
якщо би б ж же ли навіть лише тільки бо адже коли поки ніж наче немов хоча о об над під""".split())
STOP_EN = frozenset("""the a an of to and but or nor for so yet in on at by with from as into onto over under about
after before between through during without within than that if because while although though when where
which who whom whose not no is am are was were be been being my your our their""".split())
STOP_CYR = STOP_RU | STOP_UK

_PROTECT: List[Tuple["regex.Pattern[str]", bool]] = [
    (regex.compile(r"```[\s\S]*?```"), True),
    (regex.compile(r"`[^`\n]+`"), True),
    (regex.compile(r"«[^»]{1,300}»"), False),
    (regex.compile(r"„[^“”]{1,300}[“”]"), False),
    (regex.compile(r"“[^”]{1,300}”"), False),
    (regex.compile(r"\"[^\"\n]{1,300}\""), False),
    (regex.compile(r"\([^()]{1,300}\)"), False),
    (regex.compile(r"\[[^\[\]]{1,300}\]"), False),
]

_ADJ_POS = frozenset({"ADJF", "PRTF"})


@dataclass(slots=True)
class _Tok:
    text: str
    start: int
    end: int
    words: int


# ------------------------------------------------------------------ public helpers
def count_words(text: str) -> int:
    """Number of word-like tokens (punctuation-only tokens do not count)."""
    n = sum(1 for m in _TOKEN.finditer(text) if _WORDLIKE.search(m.group()))
    if n == 0 and text.strip():
        return 1
    return n


def grapheme_len(text: str) -> int:
    """Length in user-perceived characters (emoji sequences count as one)."""
    return len(_GRAPHEME.findall(text))


def detect_lang(word: str) -> str:
    w = word.lower()
    if any(c in _UK_LETTERS for c in w):
        return "uk"
    if _CYR.search(w):
        return "ru"
    if _LAT.search(w):
        return "en"
    return "other"


# ------------------------------------------------------------------ morphology (lazy, cached)
_ANALYZERS: Dict[str, Any] = {}
_FAILED: set = set()


def _analyzer(lang: str) -> Any:
    if lang in _ANALYZERS:
        return _ANALYZERS[lang]
    if lang in _FAILED:
        return None
    try:
        import pymorphy3
        an = pymorphy3.MorphAnalyzer(lang=lang)
    except Exception:  # noqa: BLE001 - morphology is optional
        _FAILED.add(lang)
        return None
    _ANALYZERS[lang] = an
    return an


def warmup() -> None:
    """Load dictionaries ahead of time (call from a worker thread at startup)."""
    _analyzer("ru")
    _analyzer("uk")
    _parse("тест", "ru")


@lru_cache(maxsize=100_000)
def _parse(word: str, lang: str) -> Tuple[Optional[str], bool]:
    an = _analyzer(lang)
    if an is None:
        return None, False
    try:
        parses = an.parse(word)
    except Exception:  # noqa: BLE001
        return None, False
    if not parses:
        return None, False
    pos = parses[0].tag.POS
    is_name = any(("Name" in p.tag or "Surn" in p.tag or "Patr" in p.tag) for p in parses[:3])
    return pos, is_name


# ------------------------------------------------------------------ small predicates
def _core(text: str) -> str:
    return _EDGE.sub("", text).lower()


# The rule list is read-only information for the UI (there is deliberately no way to switch it off).
MANDATORY_RULES: Tuple[str, ...] = ("no_lone_ya",)


def is_ya(text: str) -> bool:
    """True for the word "я" ignoring case and punctuation around it: я, Я, я, (я), «Я!»."""
    return _core(text) == "я"


_BOUND = ["мать", "тебе", "ебало", "пасть", "или", "как", "свое"]


def set_bound_words(words) -> None:
    """Words that are never sent alone (the list is editable in the Words tab)."""
    global _BOUND
    _BOUND = [w.strip().lower().replace("ё", "е") for w in words if w.strip()]


def is_bound(text: str) -> bool:
    """Exact word, stretched letters, or one typo (short words: only an extra or swapped letter)."""
    w = _core(text).lower().replace("ё", "е")
    if not w:
        return False
    sq = lambda s: re.sub(r"(.)\1+", r"\1", s)
    for b in _BOUND:
        if sq(w) == sq(b):
            return True
        if len(w) == len(b) + 1 and any(w[:i] + w[i + 1:] == b for i in range(len(w))):
            return True
        if len(w) == len(b):
            d = [i for i in range(len(w)) if w[i] != b[i]]
            if len(d) == 2 and d[1] == d[0] + 1 and w[d[0]] == b[d[1]] and w[d[1]] == b[d[0]]:
                return True
            if len(d) == 1 and len(b) >= 4:
                return True
        if len(b) >= 4 and len(w) == len(b) - 1 and any(b[:i] + b[i + 1:] == w for i in range(len(b))):
            return True
    return False


def _ends_punct(text: str) -> bool:
    return bool(_SENT_END.search(text) or _CLAUSE_END.search(text))


def _is_number(text: str) -> bool:
    return bool(_HAS_DIGIT.search(text)) and not _HAS_LETTER.search(text) and not _ends_punct(text)


def _is_cap(text: str) -> bool:
    c = _EDGE.sub("", text)
    plain = c.replace("-", "").replace("'", "").replace("’", "")
    return len(c) >= 2 and plain.isalpha() and c[0].isupper() and not c.isupper()


def _is_weak_end(text: str, default_cyr: str) -> bool:
    """True when a chunk must not end with this token."""
    if _ends_punct(text):
        return False
    core = _core(text)
    if not core:
        return False
    lang = detect_lang(core)
    if lang in ("ru", "uk"):
        return core in STOP_CYR
    if lang == "en":
        return core in STOP_EN
    return False


def _tokenize(text: str) -> List[_Tok]:
    return [_Tok(m.group(), m.start(), m.end(), 1 if _WORDLIKE.search(m.group()) else 0)
            for m in _TOKEN.finditer(text)]


def _bonus(tok: _Tok, sep_after: str) -> float:
    if "\n" in sep_after:
        return 3.0
    if _SENT_END.search(tok.text):
        return 2.5
    if _CLAUSE_END.search(tok.text):
        return 1.5
    return 0.0


# ------------------------------------------------------------------ main algorithm
def split_text(text: str, min_words: int, max_words: int,
               rng: Optional[random.Random] = None, use_morph: bool = True) -> List[str]:
    """Split `text` into chunks of min_words..max_words words (see module docstring)."""
    text = text.strip()
    if not text:
        return []
    x = max(1, int(min_words))
    y = max(x, int(max_words))
    rand: Any = rng if rng is not None else random
    toks = _tokenize(text)
    n = len(toks)
    if sum(t.words for t in toks) <= y or n < 2:
        return [text]

    default_cyr = "uk" if any(c in _UK_LETTERS for c in text) else "ru"
    glue = [False] * (n - 1)       # hard: never break between token i and i+1
    soft = [False] * (n - 1)       # soft: avoid breaking if possible

    # 1. punctuation-only tokens stay with the previous word
    for i, t in enumerate(toks):
        if t.words == 0:
            if i > 0:
                glue[i - 1] = True
            else:
                glue[0] = True

    # 1b. MANDATORY RULE: "я" always travels with the NEXT word; a final "я" is glued to the previous word.
    ya = [is_ya(t.text) or is_bound(t.text) for t in toks]
    for i in range(n - 1):
        if ya[i]:
            glue[i] = True
    if ya[n - 1]:
        glue[n - 2] = True

    # 2. protected spans: code, quotes, brackets
    starts = [t.start for t in toks]
    ends = [t.end for t in toks]
    for rx, always in _PROTECT:
        for m in rx.finditer(text):
            a = bisect.bisect_right(ends, m.start())
            b = min(bisect.bisect_left(starts, m.end()) - 1, n - 1)
            if a >= b:
                continue
            if always or sum(t.words for t in toks[a:b + 1]) <= y:
                for i in range(a, b):
                    glue[i] = True

    # 3. number + word, name + surname, adjective + noun, numeral + noun
    for i in range(n - 1):
        a, b = toks[i], toks[i + 1]
        if not glue[i]:
            if _is_number(a.text) and _HAS_LETTER.search(b.text):
                glue[i] = True
                continue
            if _is_cap(a.text) and _is_cap(b.text) and not _ends_punct(a.text):
                sentence_start = i == 0 or bool(_SENT_END.search(toks[i - 1].text))
                if not sentence_start:
                    glue[i] = True
                    continue
                if use_morph:
                    la = detect_lang(_core(a.text))
                    lb = detect_lang(_core(b.text))
                    if la in ("ru", "uk") and lb in ("ru", "uk"):
                        ca = "uk" if la == "uk" else default_cyr
                        cb = "uk" if lb == "uk" else default_cyr
                        if _parse(_core(a.text), ca)[1] and _parse(_core(b.text), cb)[1]:
                            glue[i] = True
                            continue
        if use_morph and not _ends_punct(a.text):
            la = detect_lang(_core(a.text))
            lb = detect_lang(_core(b.text))
            if la in ("ru", "uk") and lb in ("ru", "uk"):
                pa = _parse(_core(a.text), "uk" if la == "uk" else default_cyr)[0]
                pb = _parse(_core(b.text), "uk" if lb == "uk" else default_cyr)[0]
                if pb == "NOUN" and (pa in _ADJ_POS or pa == "NUMR"):
                    soft[i] = True

    # 4. units (hard-glued runs of tokens)
    units: List[Tuple[int, int, int]] = []
    i = 0
    while i < n:
        j = i
        while j < n - 1 and glue[j]:
            j += 1
        units.append((i, j, sum(t.words for t in toks[i:j + 1])))
        i = j + 1
    m_units = len(units)
    uw = [u[2] for u in units]
    weak = [_is_weak_end(toks[u[1]].text, default_cyr) for u in units]
    softb = [(u[1] < n - 1 and soft[u[1]]) for u in units]
    bonus = [_bonus(toks[u[1]], text[toks[u[1]].end:toks[u[1] + 1].start] if u[1] < n - 1 else "")
             for u in units]
    suffix = [0] * (m_units + 1)
    for k in range(m_units - 1, -1, -1):
        suffix[k] = suffix[k + 1] + uw[k]

    # 5. choose boundaries
    chunks: List[List[int]] = []          # [first_unit, last_unit, words]
    k = 0
    while k < m_units:
        remaining = suffix[k]
        if remaining <= y:
            chunks.append([k, m_units - 1, remaining])
            break
        target = rand.randint(x, y)
        cands: List[Tuple[int, int]] = []
        size = 0
        for e in range(k, m_units):
            size += uw[e]
            if size > y + 2 and cands:
                break
            cands.append((e, size))

        def score(c: Tuple[int, int]) -> float:
            e, sz = c
            s = -abs(sz - target) + bonus[e]
            left = remaining - sz
            if 0 < left < x:
                s -= 3.0
            return s

        tiers = [
            [c for c in cands if x <= c[1] <= y and not weak[c[0]] and not softb[c[0]]],
            [c for c in cands if x <= c[1] <= y and not weak[c[0]]],
            [c for c in cands if c[1] <= y + 2 and not weak[c[0]]],
            [c for c in cands if not weak[c[0]]],
            cands,
        ]
        pool = next(t for t in tiers if t)
        best = max(pool, key=lambda c: (score(c), c[1]))
        chunks.append([k, best[0], best[1]])
        k = best[0] + 1

    # 6. merge a short tail
    if len(chunks) >= 2 and chunks[-1][2] < x and chunks[-2][2] + chunks[-1][2] <= y + 1:
        tail = chunks.pop()
        chunks[-1][1] = tail[1]
        chunks[-1][2] += tail[2]

    _enforce_ya(chunks, units, ya)
    return [text[toks[units[a][0]].start:toks[units[b][1]].end] for a, b, _ in chunks]


def _enforce_ya(chunks: List[List[int]], units: List[Tuple[int, int, int]], ya: List[bool]) -> None:
    """Safety net for the "я" rule. The glue above already guarantees it; this repairs any violation by merging."""
    while len(chunks) > 1:
        for ci, (a, b, _w) in enumerate(chunks):
            first_tok, last_tok = units[a][0], units[b][1]
            lone = all(ya[first_tok:last_tok + 1])                 # the chunk consists only of "я"
            ends_ya = ya[last_tok] and ci < len(chunks) - 1        # a non-final chunk ends with "я"
            if not (lone or ends_ya):
                continue
            if ci < len(chunks) - 1:                               # push it into the next chunk
                nxt = chunks[ci + 1]
                nxt[0], nxt[2] = a, nxt[2] + chunks[ci][2]
                del chunks[ci]
            else:                                                  # last chunk: join the previous one
                prev = chunks[ci - 1]
                prev[1], prev[2] = b, prev[2] + chunks[ci][2]
                del chunks[ci]
            break
        else:
            return
