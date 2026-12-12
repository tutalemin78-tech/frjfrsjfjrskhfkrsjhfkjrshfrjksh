"""AutoTyper engine for tgcombo.

Embedded from C:\\Users\\bivak\\Desktop\\автотайпер.
Loads templates from a text file and automatically feeds lines into the chat input / sender.
Handles:
  - Full keyboard-layout-aware realistic typo generation (ЙЦУКЕН + QWERTY):
    neighbor, swap, skip, extra, double, shift, drop with weights and hurry-mode.
  - Random non-repetition window (e.g. 8-9 lines without repeated phrases).
  - Fuzzy skipping if user manually typed something similar to a template.
  - Independent settings saved in data/autotyper.json.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import logging
import math
import random
import re
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from ..config import DATA_DIR, ROOT

log = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = DATA_DIR / "autotyper.json"
DEFAULT_TEMPLATE_PATH = DATA_DIR / "autotyper_lines.txt"

_EDGE_RE = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)
TYPO_TYPES = ["neighbor", "swap", "skip", "extra", "double", "shift", "drop"]


# ───────────────────────── раскладка (ЙЦУКЕН + QWERTY) ─────────────────────────
def _build_neighbors() -> Dict[str, List[Tuple[str, float]]]:
    rows = ["йцукенгшщзхъ", "фывапролджэ", "ячсмитьбю", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
    off = [0.0, 0.25, 0.75, 0.0, 0.25, 0.75]
    pos: Dict[str, Tuple[float, float]] = {ch: (i + off[r], float(r)) for r, row in enumerate(rows) for i, ch in enumerate(row)}
    ru = "".join(rows[:3])
    nb: Dict[str, List[Tuple[str, float]]] = {}
    for a, (x1, y1) in pos.items():
        lst: List[Tuple[str, float]] = []
        for b, (x2, y2) in pos.items():
            if a == b or (a in ru) != (b in ru):
                continue
            d = math.hypot(x1 - x2, y1 - y2)
            if d < 1.5:
                lst.append((b, 1.0 / (d ** 2)))
        nb[a] = lst
    return nb


NB = _build_neighbors()


def neighbor(ch: str) -> Optional[str]:
    lst = NB.get(ch.lower())
    if not lst:
        return None
    keys = [k for k, _ in lst]
    weights = [v for _, v in lst]
    w = random.choices(keys, weights)[0]
    return w.upper() if ch.isupper() else w


def normalize_line(text: str) -> str:
    t = " ".join((text or "").split()).lower()
    return _EDGE_RE.sub("", t)


def fuzzy_similarity(a: str, b: str) -> float:
    na = normalize_line(a)
    nb = normalize_line(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.9
    return difflib.SequenceMatcher(None, na, nb).ratio()


@dataclass
class AutoTyperConfig:
    enabled: bool = False
    file: str = "data/autotyper_lines.txt"
    order: str = "shuf"                 # "shuf" | "seq"
    wpm: int = 120
    history_window_min: int = 7         # not repeated for at least 7 lines
    history_window_max: int = 9
    fuzzy_threshold: float = 0.72       # if user typed something similar, skip it
    line_delay_s: float = 1.0           # pause between lines if queue is empty

    # ── Typos system (полностью перенесено из оригинального автотайпера)
    typos_on: bool = True
    typo_chance: int = 8                # 1 - 100%
    max_word: int = 1                   # max typos per single word
    max_msg: int = 2                    # max typos per whole line (0 = unlimited)
    hurry: bool = True                  # more swap/skip when high WPM
    on_neighbor: bool = True
    on_swap: bool = True
    on_skip: bool = True
    on_extra: bool = True
    on_double: bool = True
    on_shift: bool = False
    on_drop: bool = True
    w_neighbor: int = 40
    w_swap: int = 20
    w_skip: int = 12
    w_extra: int = 8
    w_double: int = 8
    w_shift: int = 6
    w_drop: int = 6

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AutoTyperConfig":
        valid_keys = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in d.items() if k in valid_keys}
        return cls(**filtered)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class AutoTyperEngine:
    def __init__(self,
                 send_fn: Callable[[str], Any],
                 get_queue_len_fn: Optional[Callable[[], int]] = None,
                 config_path: Path = DEFAULT_CONFIG_PATH) -> None:
        self.send_fn = send_fn
        self.get_queue_len_fn = get_queue_len_fn or (lambda: 0)
        self.config_path = config_path
        self.config = AutoTyperConfig()
        self.templates: List[str] = []
        self.order: List[int] = []
        self.k: int = 0
        self.running: bool = False
        self._task: Optional[asyncio.Task[None]] = None
        # Event is created lazily inside the engine loop to avoid issues
        # when AutoTyperEngine is instantiated before an asyncio loop is running
        self._stop_event: Optional[asyncio.Event] = None
        self._paused = False

        # Anti-repeat history: last N sent lines (at least 7 lines kept)
        self.recent_sent: Deque[str] = deque(maxlen=50)
        # User manual typing: (timestamp, text)
        self.manual_inputs: Deque[Tuple[float, str]] = deque(maxlen=50)

        self.load_settings()
        self.reload_templates()

    def load_settings(self) -> None:
        if self.config_path.exists():
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8"))
                self.config = AutoTyperConfig.from_dict(data)
            except Exception as e:
                log.warning("Failed to load autotyper config: %s", e)
        else:
            self.save_settings()

    def save_settings(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(json.dumps(self.config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            log.warning("Failed to save autotyper config: %s", e)

    def reload_templates(self) -> int:
        p = Path(self.config.file)
        if not p.is_absolute():
            p = ROOT / p
        lines: List[str] = []
        if p.exists():
            for enc in ("utf-8-sig", "utf-8", "cp1251"):
                try:
                    content = p.read_text(encoding=enc)
                    lines = [ln.strip() for ln in content.splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    break
                except UnicodeDecodeError:
                    continue
                except Exception as e:
                    log.warning("Error reading template file %s: %s", p, e)
                    break
        self.templates = lines
        self._reset_order()
        return len(self.templates)

    def _reset_order(self) -> None:
        if not self.templates:
            self.order = []
            self.k = 0
            return
        self.order = list(range(len(self.templates)))
        if self.config.order == "shuf":
            random.shuffle(self.order)
        self.k = 0

    def record_manual_input(self, text: str) -> None:
        """Call when the user types something manually into the composer or sends a manual message."""
        clean = text.strip()
        if clean:
            self.manual_inputs.append((time.monotonic(), clean))

    def _is_similar_to_recent_manual(self, candidate: str) -> bool:
        now = time.monotonic()
        while self.manual_inputs and now - self.manual_inputs[0][0] > 90.0:
            self.manual_inputs.popleft()

        thresh = self.config.fuzzy_threshold
        for _, manual in self.manual_inputs:
            if fuzzy_similarity(candidate, manual) >= thresh:
                return True
        return False

    def _is_recently_sent(self, candidate: str, window: int) -> bool:
        norm_candidate = normalize_line(candidate)
        win = max(7, window)
        recent = list(self.recent_sent)[-win:]
        for prev in recent:
            if normalize_line(prev) == norm_candidate:
                return True
            if fuzzy_similarity(prev, candidate) >= 0.85:
                return True
        return False

    def pick_next_line(self) -> Optional[str]:
        if not self.templates:
            return None

        if len(self.order) != len(self.templates) or self.k >= len(self.order):
            self._reset_order()

        window = random.randint(self.config.history_window_min, self.config.history_window_max)
        attempts = 0
        max_attempts = max(len(self.templates) * 2, 20)

        while attempts < max_attempts:
            if self.k >= len(self.order):
                self._reset_order()
            if not self.order:
                return None

            idx = self.order[self.k]
            if idx >= len(self.templates):
                self._reset_order()
                idx = self.order[self.k]

            candidate = self.templates[idx]
            self.k += 1
            attempts += 1

            # 1. Check if recently sent in last N lines
            if self._is_recently_sent(candidate, window):
                continue

            # 2. Check if user typed something very similar manually
            if self._is_similar_to_recent_manual(candidate):
                continue

            return candidate

        if self.k >= len(self.order):
            self._reset_order()
        if not self.order or not self.templates:
            return None
        idx = self.order[self.k % len(self.order)]
        chosen = self.templates[idx % len(self.templates)]
        self.k += 1
        return chosen

    # ───────────────────────── реалистичные опечатки ─────────────────────────
    def _hurry_factor(self) -> float:
        wpm = self.config.wpm
        return min(2.5, max(0.6, 0.6 + wpm / 250.0)) if self.config.hurry else 1.0

    def _is_typo_applicable(self, t: str, i: int, core: str, used: Set[int]) -> bool:
        L = len(core)
        if i in used or not core[i].isalpha():
            return False
        if t == "neighbor":
            return core[i].lower() in NB
        if t == "swap":
            return (i + 1 < L and (i + 1) not in used and core[i + 1].isalpha()
                    and core[i].lower() != core[i + 1].lower())
        if t == "skip":
            return L >= 3
        if t == "drop":
            return i == L - 1 and L >= 3
        return True

    def _plan_token_typos(self, core: str, remaining_msg_typos: int) -> Dict[int, str]:
        hm = self._hurry_factor()
        p = min(1.0, (self.config.typo_chance / 100.0) * hm)
        cap = int(self.config.max_word)
        if self.config.max_msg > 0:
            cap = min(cap, remaining_msg_typos)
        plan: Dict[int, str] = {}
        used: Set[int] = set()
        n = 0

        while n < cap and random.random() < p:
            opts: Dict[str, List[int]] = {}
            for t in TYPO_TYPES:
                if not getattr(self.config, "on_" + t, False):
                    continue
                if t == "drop" and "drop" in plan.values():
                    continue
                valid_idx = [i for i in range(len(core)) if self._is_typo_applicable(t, i, core, used)]
                if valid_idx:
                    opts[t] = valid_idx
            if not opts:
                break

            type_weights = [getattr(self.config, "w_" + t, 10) * (hm ** 0.5 if t in ("swap", "skip") else 1.0) for t in opts]
            chosen_type = random.choices(list(opts), type_weights)[0]
            chosen_pos = random.choice(opts[chosen_type])
            plan[chosen_pos] = chosen_type
            used.add(chosen_pos)
            if chosen_type == "swap":
                used.add(chosen_pos + 1)
            n += 1

        return plan

    def _apply_typos_to_token(self, core: str, plan: Dict[int, str]) -> str:
        out: List[str] = []
        i = 0
        L = len(core)
        while i < L:
            ch = core[i]
            t = plan.get(i)
            if t == "neighbor":
                out.append(neighbor(ch) or ch)
                i += 1
            elif t == "swap":
                out.append(core[i + 1])
                out.append(core[i])
                i += 2
            elif t in ("skip", "drop"):
                # пропуск буквы
                i += 1
            elif t == "extra":
                out.append(ch)
                out.append(neighbor(ch) or ch)
                i += 1
            elif t == "double":
                out.append(ch)
                out.append(ch)
                i += 1
            elif t == "shift":
                out.append(ch.swapcase())
                i += 1
            else:
                out.append(ch)
                i += 1
        return "".join(out)

    def apply_typos(self, text: str) -> str:
        """Applies realistic human typos to the given text line based on autotyper settings."""
        if not self.config.typos_on or not text:
            return text

        result_tokens: List[str] = []
        msg_typos = 0
        max_msg = int(self.config.max_msg)

        # Tokenize by word-sequences + trailing whitespace/punctuation
        for m in re.finditer(r"\S+\s*", text):
            tok = m.group()
            # separate word core from punctuation/spaces
            core = tok.rstrip()
            trail = tok[len(core):]

            rem = max(0, max_msg - msg_typos) if max_msg > 0 else 99
            if rem > 0 and len(core) >= 2:
                plan = self._plan_token_typos(core, rem)
                msg_typos += len(plan)
                mutated_core = self._apply_typos_to_token(core, plan)
            else:
                mutated_core = core

            result_tokens.append(mutated_core + trail)

        return "".join(result_tokens)

    # ───────────────────────── запуск / остановка ─────────────────────────
    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def next_line_with_typos(self) -> Optional[str]:
        """Produce the next line with human-like typos applied, or None if paused/queue full/no line."""
        if not self.running or self._paused:
            return None
        q_len = self.get_queue_len_fn()
        if q_len > 2:
            return None
        line = self.pick_next_line()
        if line is None:
            return None
        final_line = self.apply_typos(line)
        self.recent_sent.append(line)
        return final_line

    # ───────────────────────── запуск / остановка ─────────────────────────
    def start(self) -> bool:
        if self.running:
            return True
        if not self.templates:
            self.reload_templates()
        if not self.templates:
            return False

        self.running = True
        self.config.enabled = True
        self.save_settings()
        self._paused = False
        return True

    def stop(self) -> None:
        self.running = False
        self.config.enabled = False
        self.save_settings()
        self._paused = False
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None
        self._stop_event = None

    def toggle(self) -> bool:
        if self.running:
            self.stop()
            return False
        else:
            return self.start()

    async def _loop(self) -> None:
        stop_ev = asyncio.Event()
        self._stop_event = stop_ev
        try:
            while self.running:
                if self._paused:
                    await asyncio.sleep(0.2)
                    continue

                q_len = self.get_queue_len_fn()
                if q_len > 2:
                    await asyncio.sleep(0.3)
                    continue

                line = self.pick_next_line()
                if line is not None:
                    # Apply human-like realistic typos
                    final_line = self.apply_typos(line)
                    self.recent_sent.append(line)

                    try:
                        res = self.send_fn(final_line)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception as e:
                        log.warning("AutoTyper send error: %s", e)

                delay = max(0.4, self.config.line_delay_s)
                try:
                    await asyncio.wait_for(stop_ev.wait(), timeout=delay)
                    break
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            pass
        finally:
            self.running = False
