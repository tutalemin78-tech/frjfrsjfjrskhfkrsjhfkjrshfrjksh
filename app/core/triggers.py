"""Trigger words ("Триггеры" tab).

When somebody writes a trigger word in the chat you are sitting in, the app:
- finishes the current line / chunk being sent,
- pauses the queue,
- responds with one of up to 50 configured templates (chunked like in Combo mode at the configured WPM speed),
- alternates responses without repeating what was sent in the last 5 replies,
- resumes the queue where it left off.

Pure Python (no Qt / Telethon), fully unit-tested.
"""
from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple, Union

MODE_EQUALS = "equals"        # the whole message is the trigger ("123", "123!", " 123 ")
MODE_CONTAINS = "contains"    # the trigger is a separate word / phrase somewhere in the message
MODE_STARTS = "starts"        # the message starts with the trigger
MODES = (MODE_EQUALS, MODE_CONTAINS, MODE_STARTS)

MAX_REPLIES_PER_TRIGGER = 50

ERR_EMPTY = "empty"
ERR_MODE = "mode"
OK_ADDED = "added"
OK_UPDATED = "updated"
ERR_INDEX = "index"

_EDGE = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)       # punctuation / spaces around the text


def normalize(text: str) -> str:
    """casefold + single spaces + no punctuation at the edges:  ' 123! ' -> '123'."""
    t = " ".join((text or "").split()).casefold()
    return _EDGE.sub("", t)


class Trigger:
    def __init__(self,
                 trigger: str,
                 reply: Union[str, List[str]] = "",
                 mode: str = MODE_EQUALS,
                 wpm: int = 0,
                 delay_s: float = 1.5,
                 replies: Optional[List[str]] = None) -> None:
        self.trigger = " ".join((trigger or "").split())
        self.mode = mode if mode in MODES else MODE_EQUALS
        self.wpm = max(0, min(600, int(wpm or 0)))
        self.delay_s = max(0.0, min(10.0, 1.5 if delay_s is None else float(delay_s)))
        self._recent: Deque[str] = deque(maxlen=20)

        # Build clean replies list (up to MAX_REPLIES_PER_TRIGGER = 50)
        reps: List[str] = []
        if replies is not None:
            reps = [str(r).strip() for r in replies if str(r).strip()]
        elif isinstance(reply, list):
            reps = [str(r).strip() for r in reply if str(r).strip()]
        elif isinstance(reply, str) and reply.strip():
            reps = [reply.strip()]
        self.replies: List[str] = reps[:MAX_REPLIES_PER_TRIGGER]

    @property
    def reply(self) -> str:
        """Backwards compatibility for code/tests reading .reply directly."""
        return self.replies[0] if self.replies else ""

    def pick_reply(self) -> str:
        """Alternates up to 50 response templates; NEVER repeats what was sent in the last 7 replies!"""
        if not self.replies:
            return ""
        if len(self.replies) == 1:
            return self.replies[0]

        # Exclude the last 7 replies sent for this trigger (or fewer if total templates <= 7)
        win = min(len(self.replies) - 1, 7)
        forbidden = set(list(self._recent)[-win:]) if win > 0 else set()
        candidates = [r for r in self.replies if r not in forbidden]
        if not candidates:
            last_one = self._recent[-1] if self._recent else None
            candidates = [r for r in self.replies if r != last_one] or self.replies

        chosen = random.choice(candidates)
        self._recent.append(chosen)
        return chosen

    def matches(self, text: str) -> bool:
        want = normalize(self.trigger)
        got = normalize(text)
        if not want or not got:
            return False
        if self.mode == MODE_EQUALS:
            return got == want
        if self.mode == MODE_STARTS:
            return got.startswith(want)
        return re.search(rf"(?<!\w){re.escape(want)}(?!\w)", got, re.UNICODE) is not None

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, Trigger):
            return False
        return (normalize(self.trigger) == normalize(other.trigger)
                and self.mode == other.mode
                and self.replies == other.replies
                and self.wpm == other.wpm
                and self.delay_s == other.delay_s)

    def __repr__(self) -> str:
        return f"Trigger({self.trigger!r}, replies={len(self.replies)}, mode={self.mode!r}, wpm={self.wpm})"


def validate(trigger: str,
             reply: Union[str, List[str]] = "",
             mode: str = MODE_EQUALS,
             wpm: int = 0,
             delay_s: float = 1.5,
             replies: Optional[List[str]] = None) -> Tuple[Optional[Trigger], str]:
    trigger = " ".join((trigger or "").split())
    if not normalize(trigger):
        return None, ERR_EMPTY

    reps: List[str] = []
    if replies is not None:
        reps = [str(r).strip() for r in replies if str(r).strip()]
    elif isinstance(reply, list):
        reps = [str(r).strip() for r in reply if str(r).strip()]
    elif isinstance(reply, str) and reply.strip():
        reps = [reply.strip()]

    if not reps:
        return None, ERR_EMPTY
    if mode not in MODES:
        return None, ERR_MODE

    return Trigger(trigger=trigger, replies=reps, mode=mode, wpm=wpm, delay_s=delay_s), ""


class TriggerBook:
    """Ordered list of triggers; the same trigger + mode (ignoring case) is stored once. UI thread only."""

    def __init__(self, rules: Optional[Iterable[Trigger]] = None) -> None:
        self._rules: List[Trigger] = []
        for r in rules or []:
            self.add(r.trigger, r.replies, r.mode, r.wpm, r.delay_s)

    def rules(self) -> List[Trigger]:
        return list(self._rules)

    def __len__(self) -> int:
        return len(self._rules)

    def _find(self, rule: Trigger) -> int:
        key = (normalize(rule.trigger), rule.mode)
        for i, r in enumerate(self._rules):
            if (normalize(r.trigger), r.mode) == key:
                return i
        return -1

    def add(self,
            trigger: str,
            reply: Union[str, List[str]] = "",
            mode: str = MODE_EQUALS,
            wpm: int = 0,
            delay_s: float = 1.5,
            replies: Optional[List[str]] = None) -> Tuple[bool, str]:
        rule, err = validate(trigger, reply=reply, mode=mode, wpm=wpm, delay_s=delay_s, replies=replies)
        if rule is None:
            return False, err
        i = self._find(rule)
        if i >= 0:
            self._rules[i] = rule
            return True, OK_UPDATED
        self._rules.append(rule)
        return True, OK_ADDED

    def update(self,
               index: int,
               trigger: str,
               reply: Union[str, List[str]] = "",
               mode: str = MODE_EQUALS,
               wpm: int = 0,
               delay_s: float = 1.5,
               replies: Optional[List[str]] = None) -> Tuple[bool, str]:
        if not 0 <= index < len(self._rules):
            return False, ERR_INDEX
        rule, err = validate(trigger, reply=reply, mode=mode, wpm=wpm, delay_s=delay_s, replies=replies)
        if rule is None:
            return False, err
        self._rules[index] = rule
        return True, OK_UPDATED

    def remove(self, index: int) -> bool:
        if 0 <= index < len(self._rules):
            del self._rules[index]
            return True
        return False

    def match(self, text: str) -> Optional[Trigger]:
        """The first rule that fits the incoming message (equals beats contains: the most exact rule wins)."""
        best: Optional[Trigger] = None
        for r in self._rules:
            if r.matches(text):
                if r.mode == MODE_EQUALS:
                    return r
                if best is None:
                    best = r
        return best

    def to_json(self) -> List[Dict[str, Any]]:
        return [{
            "trigger": r.trigger,
            "reply": r.reply,
            "replies": r.replies,
            "mode": r.mode,
            "wpm": r.wpm,
            "delay_s": r.delay_s
        } for r in self._rules]

    @classmethod
    def from_json(cls, data: Any) -> "TriggerBook":
        book = cls()
        if isinstance(data, list):
            for it in data:
                if isinstance(it, dict):
                    trig = str(it.get("trigger", ""))
                    reps = it.get("replies")
                    if not reps and "reply" in it:
                        reps = [str(it["reply"])]
                    mode = str(it.get("mode", MODE_EQUALS))
                    wpm = int(it.get("wpm", 0) or 0)
                    raw_delay = it.get("delay_s", 1.5)
                    delay_s = float(raw_delay) if raw_delay is not None else 1.5
                    book.add(trig, reply=reps or [], mode=mode, wpm=wpm, delay_s=delay_s)
        return book


def pick_delay(lo: Any, hi: Any, rnd: Any) -> float:
    """A random wait in [lo, hi] seconds; bad values fall back to 2-4 s."""
    try:
        a, b = float(lo), float(hi)
    except (TypeError, ValueError):
        a, b = 2.0, 4.0
    a, b = max(0.0, min(a, b)), max(0.0, max(a, b))
    return a if a == b else rnd.uniform(a, b)
