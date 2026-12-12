"""Endurance ("Выдержка"): keep the MESSAGE RATE under Telegram's flood limits without slowing the typing.

Why: Telegram limits how many MESSAGES you may send, not how many words. At 300 WPM with 2-3 word chunks the
app produces ~2 messages per second - far more than a chat tolerates for long - so a FloodWait ("stop") hits
after a few dozen messages.

How it works (the typing timeline and the WPM are never touched):
  * every chat has a bucket of "message tokens": `burst` tokens at the start, refilled at `per_minute`/60 per second
    (groups and channels are stricter: x `group_factor`);
  * while tokens are available chunks go out one by one exactly as typed;
  * when the bucket is empty the chunks that were already typed (waiting for the network) and belong to the SAME
    message are MERGED into one bigger message. Fewer messages, the same words per minute, no stop.
  * after a real FloodWait the limit is lowered automatically (x0.8, at most down to x0.5) and recovers in ~5 minutes.

No Qt / Telethon here; the module is unit-tested.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Optional

from ..timers import now_ns

NS = 1_000_000_000
RECOVERY_PER_S = 0.5 / 300.0          # the penalty heals completely within ~5 minutes without a flood
MIN_PENALTY = 0.5
MIN_RATE_PER_S = 0.25                 # never slower than 15 messages/min: a held message waits at most ~4 s
MAX_MERGED_CHARS = 3500               # Telegram's message limit is 4096


@dataclass
class GuardConfig:
    enabled: bool = True
    burst: int = 20                   # messages that may leave back-to-back
    per_minute: int = 40              # sustained messages per minute in ONE chat
    group_factor: float = 0.5         # groups / channels: stricter
    _penalty: float = field(default=1.0, repr=False)
    _penalty_t: int = field(default=0, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    # ---- configuration (called from the UI thread; plain attribute writes are atomic)
    def update(self, enabled: Optional[bool] = None, burst: Optional[int] = None,
               per_minute: Optional[int] = None) -> None:
        if enabled is not None:
            self.enabled = bool(enabled)
        if burst is not None:
            self.burst = max(3, min(60, int(burst)))
        if per_minute is not None:
            self.per_minute = max(6, min(120, int(per_minute)))

    # ---- auto-tuning after a real FloodWait
    def penalty(self, t_ns: Optional[int] = None) -> float:
        t = now_ns() if t_ns is None else t_ns
        with self._lock:
            if self._penalty < 1.0 and self._penalty_t:
                self._penalty = min(1.0, self._penalty + (t - self._penalty_t) / NS * RECOVERY_PER_S)
            self._penalty_t = t
            return self._penalty

    def after_flood(self, t_ns: Optional[int] = None) -> float:
        t = now_ns() if t_ns is None else t_ns
        cur = self.penalty(t)
        with self._lock:
            self._penalty = max(MIN_PENALTY, cur * 0.8)
            self._penalty_t = t
            return self._penalty

    def reset_penalty(self) -> None:
        with self._lock:
            self._penalty = 1.0
            self._penalty_t = 0

    # ---- effective numbers
    def capacity(self, is_group: bool, t_ns: Optional[int] = None) -> float:
        f = self.group_factor if is_group else 1.0
        return max(2.0, self.burst * f * self.penalty(t_ns))

    def rate_per_s(self, is_group: bool, t_ns: Optional[int] = None) -> float:
        f = self.group_factor if is_group else 1.0
        return max(MIN_RATE_PER_S, self.per_minute / 60.0 * f * self.penalty(t_ns))

    def effective_per_minute(self, is_group: bool = False) -> int:
        return round(self.rate_per_s(is_group) * 60)


class TokenBucket:
    """Message tokens of one chat. Time is passed in (ns) so the class is fully testable."""

    def __init__(self, cfg: GuardConfig, is_group: bool) -> None:
        self.cfg = cfg
        self.is_group = is_group
        self.tokens: Optional[float] = None
        self._t = 0

    def _refill(self, t_ns: int) -> None:
        cap = self.cfg.capacity(self.is_group, t_ns)
        if self.tokens is None:                      # a fresh chat starts with a full bucket
            self.tokens, self._t = cap, t_ns
            return
        dt = max(0, t_ns - self._t) / NS
        self.tokens = min(cap, self.tokens + dt * self.cfg.rate_per_s(self.is_group, t_ns))
        self._t = t_ns

    def wait_seconds(self, t_ns: Optional[int] = None) -> float:
        """0 when a message may go out now, otherwise how long to wait for the next token."""
        t = now_ns() if t_ns is None else t_ns
        self._refill(t)
        assert self.tokens is not None
        if self.tokens >= 1.0:
            return 0.0
        return (1.0 - self.tokens) / self.cfg.rate_per_s(self.is_group, t)

    def consume(self, t_ns: Optional[int] = None) -> None:
        t = now_ns() if t_ns is None else t_ns
        self._refill(t)
        assert self.tokens is not None
        self.tokens = max(0.0, self.tokens - 1.0)


# the one shared configuration (UI writes it, every chat pipeline reads it)
guard_config = GuardConfig()
