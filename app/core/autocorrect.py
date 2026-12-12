"""Typo auto-correction ("Ошибки" tab).

The user keeps a list of pairs  typo -> right  (e.g. "пирвет" -> "привет").
Every outgoing text is passed through :func:`corrector.apply` BEFORE it is split into chunks,
so the queue, the "typing" preview and the word counter already see the corrected text.

Rules of the game
* whole words only ("привет" never touches "приветствие");
* matching ignores case; the result follows the case of what was typed:
      ПИРВЕТ -> ПРИВЕТ    Пирвет -> Привет    пирвет -> привет (exactly as stored)
* one pass, no chains (a->b and b->c do NOT turn a into c);
* untouched: links, e-mails, @mentions, #hashtags, `inline code` and ``` code blocks ```;
* punctuation around a word is kept ("пирвет," -> "привет,").

No Qt / Telethon imports here, the module is fully unit-testable.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

# A word = letters/digits (any alphabet); an apostrophe or hyphen BETWEEN letters stays inside the word.
_WORD = r"[^\W_]+(?:['\u2019\-][^\W_]+)*"
_PROTECTED = (
    r"```[\s\S]*?```"                              # code block
    r"|`[^`\n]*`"                                  # inline code
    r"|(?:https?://|www\.)\S+"                     # links
    r"|[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"            # e-mail
    r"|[@#]\w+"                                    # @mention / #hashtag
)
_TOKEN_RE = re.compile(rf"(?P<prot>{_PROTECTED})|(?P<word>{_WORD})", re.UNICODE)
_WORD_FULL_RE = re.compile(_WORD, re.UNICODE)

# Error codes returned by RuleBook (the UI turns them into translated messages).
OK_ADDED = "added"
OK_UPDATED = "updated"
ERR_EMPTY = "empty"
ERR_SAME = "same"
ERR_MULTIWORD = "multiword"
ERR_BADCHARS = "badchars"
ERR_EXISTS = "exists"
ERR_NO_SEPARATOR = "no_separator"
ERR_INDEX = "index"


def _key(word: str) -> str:
    return word.casefold()


def apply_case(typed: str, right: str) -> str:
    """Give `right` the same 'case style' as the typed word."""
    letters = [c for c in typed if c.isalpha()]
    if len(letters) >= 2 and all(c.isupper() for c in letters):
        return right.upper()                                           # ПИРВЕТ -> ПРИВЕТ
    if letters and letters[0].isupper() and all(c.islower() for c in letters[1:]):
        return right[:1].upper() + right[1:]                           # Пирвет -> Привет
    return right                                                       # пирвет -> привет


def correct_with_map(text: str, mapping: Dict[str, str]) -> str:
    """Single-pass whole-word replacement using a casefolded {typo: right} map."""
    if not text or not mapping:
        return text

    def repl(m: "re.Match[str]") -> str:
        if m.group("prot") is not None:
            return m.group(0)
        word = m.group("word")
        right = mapping.get(_key(word))
        return word if right is None else apply_case(word, right)

    return _TOKEN_RE.sub(repl, text)


@dataclass(frozen=True)
class Rule:
    wrong: str
    right: str


def validate(wrong: str, right: str) -> Tuple[Optional[Rule], str]:
    """Return (Rule, "") or (None, error_code)."""
    wrong = (wrong or "").strip()
    right = " ".join((right or "").split())
    if not wrong or not right:
        return None, ERR_EMPTY
    if len(wrong.split()) != 1:
        return None, ERR_MULTIWORD
    if not _WORD_FULL_RE.fullmatch(wrong):
        return None, ERR_BADCHARS
    if _key(wrong) == _key(right):
        return None, ERR_SAME
    return Rule(wrong, right), ""


_SEPARATORS = ("->", "=>", "\u2192", "=", "\t")


def parse_line(line: str) -> Optional[Tuple[str, str]]:
    """'пирвет = привет' / 'пирвет -> привет' / 'пирвет → привет' -> ('пирвет', 'привет')."""
    best: Optional[Tuple[int, str]] = None
    for sep in _SEPARATORS:
        pos = line.find(sep)
        if pos > 0 and (best is None or pos < best[0]):
            best = (pos, sep)
    if best is None:
        return None
    pos, sep = best
    return line[:pos].strip(), line[pos + len(sep):].strip()


class RuleBook:
    """Ordered, de-duplicated (case-insensitive) list of rules. Not thread-safe: use from the UI thread."""

    def __init__(self, rules: Optional[Iterable[Rule]] = None) -> None:
        self._rules: List[Rule] = []
        for r in rules or []:
            self.add(r.wrong, r.right)

    # ---- access
    def rules(self) -> List[Rule]:
        return list(self._rules)

    def __len__(self) -> int:
        return len(self._rules)

    def _index_of(self, wrong: str) -> int:
        k = _key(wrong)
        for i, r in enumerate(self._rules):
            if _key(r.wrong) == k:
                return i
        return -1

    def build_map(self) -> Dict[str, str]:
        return {_key(r.wrong): r.right for r in self._rules}

    # ---- editing
    def add(self, wrong: str, right: str) -> Tuple[bool, str]:
        rule, err = validate(wrong, right)
        if rule is None:
            return False, err
        i = self._index_of(rule.wrong)
        if i >= 0:                       # duplicate typo -> update the existing rule
            self._rules[i] = rule
            return True, OK_UPDATED
        self._rules.append(rule)
        return True, OK_ADDED

    def update(self, index: int, wrong: str, right: str) -> Tuple[bool, str]:
        if not 0 <= index < len(self._rules):
            return False, ERR_INDEX
        rule, err = validate(wrong, right)
        if rule is None:
            return False, err
        other = self._index_of(rule.wrong)
        if other >= 0 and other != index:
            return False, ERR_EXISTS
        self._rules[index] = rule
        return True, OK_UPDATED

    def remove(self, index: int) -> bool:
        if 0 <= index < len(self._rules):
            del self._rules[index]
            return True
        return False

    def add_bulk(self, text: str) -> Tuple[int, int, List[Tuple[int, str, str]]]:
        """Parse many lines. Returns (added, updated, skipped[(line_no, line, error_code)])."""
        added = updated = 0
        skipped: List[Tuple[int, str, str]] = []
        for n, raw in enumerate((text or "").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            pair = parse_line(line)
            if pair is None:
                skipped.append((n, line, ERR_NO_SEPARATOR))
                continue
            ok, code = self.add(*pair)
            if not ok:
                skipped.append((n, line, code))
            elif code == OK_ADDED:
                added += 1
            else:
                updated += 1
        return added, updated, skipped

    # ---- persistence (settings.json: [{"wrong": "...", "right": "..."}])
    def to_json(self) -> List[Dict[str, str]]:
        return [{"wrong": r.wrong, "right": r.right} for r in self._rules]

    @classmethod
    def from_json(cls, data: Any) -> "RuleBook":
        book = cls()
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    book.add(str(item.get("wrong", "")), str(item.get("right", "")))
        return book


class AutoCorrector:
    """Thread-safe holder of the active map. The engine thread reads it, the UI thread replaces it."""

    def __init__(self) -> None:
        self._map: Dict[str, str] = {}
        self._lock = threading.Lock()

    def set_map(self, mapping: Dict[str, str]) -> None:
        with self._lock:
            self._map = dict(mapping)          # swap the whole snapshot

    def set_rules(self, rules: Iterable[Rule]) -> None:
        self.set_map({_key(r.wrong): r.right for r in rules})

    def clear(self) -> None:
        self.set_map({})

    def apply(self, text: str) -> str:
        return correct_with_map(text, self._map)     # reading the reference is atomic

    def __len__(self) -> int:
        return len(self._map)


# the single instance used by the Combo engine and the controller
corrector = AutoCorrector()


def apply_autocorrect(text: str, rules: Iterable[Rule]) -> str:
    """Convenience helper (tests, one-off use)."""
    return correct_with_map(text, {_key(r.wrong): r.right for r in rules})
