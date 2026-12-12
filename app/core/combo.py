"""Combo engine: exact-speed "typing" timeline -> ordered outbox, queue, FloodWait handling.

Architecture (one ChatPipeline per chat, all run concurrently in one asyncio loop):

    submit_text() -> split into chunks -> QueueItem(start_ns, deadline_ns) on the chat TIMELINE
    Typist   : sleeps to the ABSOLUTE deadline of the head chunk, then hands it to the Outbox
               (never waits for the network)
    Outbox   : strict FIFO sender; a slow network only makes it accumulate ("lag")

Timeline rules (integer nanoseconds, time.perf_counter_ns):
    queue empty      -> cursor = now
    otherwise        -> cursor = deadline of the previous chunk
    deadline_k = cursor + duration_k ;  cursor = deadline_k
Single (unsplit) messages and media have duration 0 -> they leave the moment they reach the head.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Protocol, Set

from ..timers import now_ns, sleep_until_ns
from .autocorrect import corrector
from .guard import MAX_MERGED_CHARS, TokenBucket, guard_config
from .segmenter import count_words, grapheme_len, split_text

log = logging.getLogger(__name__)

MIN_WPM = 30
MAX_WPM = 600
LATE_RESET_NS = 1_000_000_000      # lateness above 1 s (PC sleep...) -> reset the timeline
LATE_SMOOTH_NS = 25_000_000        # lateness above 25 ms (UI / OS hiccup) -> re-time the rest, keep the spacing
MIN_GAP_NS = 300_000_000           # plain (Combo off) messages queued behind a busy queue: never the same instant
CATCHUP_BACKLOG = 3                # merge waiting chunks only when the network is REALLY behind by this many chunks
Sink = Callable[[Dict[str, Any]], None]

_item_ids = itertools.count(1)
_group_ids = itertools.count(1)


class FloodWait(Exception):
    """Raised by a transport when Telegram answers with FloodWait / SlowMode."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"FloodWait {seconds}s")
        self.seconds = max(1, int(seconds))


@dataclass(frozen=True)
class ComboParams:
    wpm: int = 300
    method: str = "words"            # "words" | "standard"
    min_words: int = 2
    max_words: int = 4
    humanize: bool = False           # off: every chunk takes exactly words x 60 / WPM
    reply_all: bool = False
    rhythm: bool = False             # (kept for old settings) text-based weighting; Humanize implies it
    instant_single: bool = True      # a lone 1-2 word message on an EMPTY queue leaves at once (False: typed too)
    auto_size: bool = False          # chunk size follows the speed like a human sends (False: use min/max words)
    interval_s: float = 1.3          # auto mode: a message about every N seconds (never faster than the rate limit)
    humanize_pct: int = 15           # Humanize: random +-N% in the time of every chunk (the total stays exact)
    reaction_s: float = 0.0          # a human reaction time before a NEW burst starts (0 = off, instant)
    instant_first: bool = False      # first chunk of a long message on empty queue leaves instantly
    race_mode: bool = False          # "Гонка" (ебашинг): maximum typing speed to outpace opponent
    burst_cadence: bool = True       # Natural 2-4 word bursts
    punctuation_pause: bool = True   # Natural breath on commas, dots
    complex_word_delay: bool = True  # Longer words take naturally more time
    micro_jitter: bool = True        # Subtle micro-variance per keystroke

    def normalized(self) -> "ComboParams":
        wpm = max(MIN_WPM, min(MAX_WPM, int(self.wpm)))
        lo = max(1, int(self.min_words))
        hi = max(lo, int(self.max_words))
        method = "words"                      # the ONE counting method: words x 60 / WPM
        if self.race_mode:
            # Race mode: no reaction delay, first chunk instant, rapid bursts
            return ComboParams(wpm, method, min(lo, 2), min(hi, 3), False, bool(self.reply_all), False,
                               True, False, 0.8, 5, 0.0, True, True, False, False, False, False)
        return ComboParams(wpm, method, lo, hi, bool(self.humanize), bool(self.reply_all), bool(self.rhythm),
                           bool(self.instant_single), bool(self.auto_size),
                           max(0.5, min(5.0, float(self.interval_s or 1.3))),
                           max(0, min(40, int(self.humanize_pct))), max(0.0, min(5.0, float(self.reaction_s or 0.0))),
                           bool(self.instant_first), bool(self.race_mode), bool(self.burst_cadence),
                           bool(self.punctuation_pause), bool(self.complex_word_delay), bool(self.micro_jitter))

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ComboParams":
        return ComboParams(d.get("wpm", 300), d.get("method", "words"), d.get("min_words", 2),
                           d.get("max_words", 4), d.get("humanize", False),
                           d.get("reply_all", False), d.get("rhythm", True), d.get("instant_single", True),
                           d.get("auto_size", False), d.get("interval_s", 1.3), d.get("humanize_pct", 15),
                           d.get("reaction_s", 0.0), d.get("instant_first", True),
                           d.get("race_mode", False), d.get("burst_cadence", True),
                           d.get("punctuation_pause", True), d.get("complex_word_delay", True),
                           d.get("micro_jitter", True)).normalized()



@dataclass
class MediaPayload:
    paths: List[str]
    as_album: bool = True


@dataclass
class SentInfo:
    msg_id: Optional[int] = None
    date: Optional[float] = None
    payload: Optional[Dict[str, Any]] = None


class Transport(Protocol):
    async def send(self, item: "QueueItem") -> SentInfo: ...


@dataclass
class QueueItem:
    id: int
    group_id: int
    chat_id: int
    text: str
    duration_ns: int
    units: float
    words: int
    media: Optional[MediaPayload] = None
    reply_to: Optional[int] = None
    thread_root: Optional[int] = None
    group_text: str = ""
    wpm: int = 0
    method: str = "words"
    index: int = 0
    total: int = 1
    start_ns: int = 0
    deadline_ns: int = 0
    dispatch_ns: int = 0
    delivered_ns: int = 0
    cancelled: bool = False
    sep_after: str = " "          # whitespace that followed this chunk in the original text
    merged: int = 0               # how many chunks were merged into this message by the endurance guard
    gap: bool = False             # a plain message waiting its turn: only a short gap, no typing preview, no WPM stats
    due_ns: int = 0               # when the chunk is really handed to the network (deadline minus the send lead)
    lead_ns: int = 0              # how much earlier than the deadline it was sent, so it ARRIVES on time
    race_mode: bool = False       # Race mode (ебашинг): bypass endurance guard pacing


@dataclass
class SubmitResult:
    ok: bool
    reason: str = ""
    chunks: int = 0
    flood_remaining: float = 0.0


@dataclass
class Stats:
    messages: int = 0
    chunks: int = 0
    words: int = 0
    units: float = 0.0
    active_ns: int = 0
    merged: int = 0               # chunks merged by the endurance guard (fewer messages, same words)

    def avg_wpm(self) -> float:
        return self.units * 60e9 / self.active_ns if self.active_ns > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {"messages": self.messages, "chunks": self.chunks, "words": self.words,
                "units": self.units, "active_ns": self.active_ns, "avg_wpm": round(self.avg_wpm(), 1),
                "merged": self.merged, "limit_pm": guard_config.effective_per_minute(False)}

    def load(self, d: Dict[str, Any]) -> None:
        try:
            self.messages = int(d.get("messages", 0))
            self.chunks = int(d.get("chunks", 0))
            self.words = int(d.get("words", 0))
            self.units = float(d.get("units", 0.0))
            self.active_ns = int(d.get("active_ns", 0))
        except (TypeError, ValueError):
            pass


# ----------------------------------------------------------------------------- planning
def chunk_units(text: str, method: str) -> float:
    if method == "standard":
        return (grapheme_len(text) + 1) / 5.0
    return float(count_words(text))


def base_duration_ns(text: str, p: ComboParams) -> int:
    """words: words*60/WPM ; standard: (len+1)*12/WPM  (integer ns, no randomness)."""
    if p.method == "standard":
        return (grapheme_len(text) + 1) * 12_000_000_000 // p.wpm
    return count_words(text) * 60_000_000_000 // p.wpm


def auto_range(wpm: int, interval_s: float, limit_per_min: float = 0.0) -> "tuple[int, int]":
    """Chunk size (min, max words) so that messages leave about every `interval_s` seconds - and never faster than
    the chat's message rate limit allows. At 300 WPM a message every 1.7 s is ~8 words: how a fast human sends."""
    interval = max(0.5, interval_s)
    if limit_per_min > 0:
        interval = max(interval, 60.0 / limit_per_min * 1.15)
    centre = wpm / 60.0 * interval
    lo = max(2, round(centre * 0.7))
    hi = max(lo + 1, round(centre * 1.3))
    return int(lo), int(hi)


def rhythm_weight(chunk: str, p: Optional[ComboParams] = None) -> float:
    """Relative typing effort of a chunk: characters + natural breathing and punctuation pauses."""
    core = chunk.strip()
    w = float(grapheme_len(core.replace(" ", "")) or 1)

    # Complex / long words (legit humanization feature)
    if p is None or p.complex_word_delay:
        for wd in core.split():
            if len(wd) >= 7:
                w += 2.0

    # Punctuation pauses (legit humanization feature)
    if p is None or p.punctuation_pause:
        tail = core.rstrip("\"'\u00bb\u201d)]}")[-1:]
        if tail in (",", ";", ":", "\u2014", "\u2013", "-"):
            w += 3.5                                   # comma / dash: a short breath
        elif tail in (".", "!", "?", "\u2026"):
            w += 6.5                                   # end of sentence: a longer one
    return w


def jitter_ns(base_ns: int, pct: float = 0.08,
              rng: Optional[random.Random] = None) -> int:
    """Add ±pct Gaussian jitter to base_ns.

    Uses a normal distribution with sigma = pct/3 so that ~99.7% of samples
    fall within ±pct of the base value.  Always returns at least 1 ns.
    """
    r = rng or random
    j = r.gauss(0, pct / 3)   # normal distribution, 3-sigma = pct
    return max(1, int(base_ns * (1 + j)))


def plan_durations(chunks: List[str], p: ComboParams, rng: random.Random) -> List[int]:
    """Time of every chunk of ONE message. The TOTAL is always exactly per WPM; rhythm / humanize only decide how
    that total is shared between the chunks (so the delivery is not a metronome).

    Even when humanize is off a small baseline jitter (±5%) is applied between
    chunks so that equal-size messages do not look like a metronome.
    """
    base = [base_duration_ns(c, p) for c in chunks]
    if len(base) < 2:
        return base
    total = sum(base)
    if p.race_mode:
        # Race mode (гонка/ебашинг): minimal equalized delays, maximum speed
        return base
    if p.rhythm or p.humanize:
        weights = [rhythm_weight(c, p) for c in chunks]               # long words / punctuation take longer
        mean = sum(weights) / len(weights)
        weights = [max(w, 0.4 * mean) for w in weights]
        # Burst cadence: natural oscillation between quick burst and slight breath
        if p.burst_cadence and len(weights) > 2:
            for idx in range(len(weights)):
                weights[idx] *= (0.92 if idx % 2 == 0 else 1.08)
        if p.humanize:
            pct = max(0, min(40, p.humanize_pct)) / 100.0           # + a random +-N% per chunk
            weights = [w * rng.uniform(1.0 - pct, 1.0 + pct) for w in weights]
            if p.micro_jitter:
                weights = [w * (1.0 + rng.gauss(0, 0.04)) for w in weights]
        s = sum(weights) or 1.0
        out = [max(1, int(total * w / s)) for w in weights]
    else:
        # No rhythm/humanize — apply a subtle ±5% per-chunk jitter so messages
        # don't feel like a machine-gun metronome.
        raw = [jitter_ns(d, pct=0.05, rng=rng) for d in base]
        s = sum(raw) or 1.0
        out = [max(1, int(total * w / s)) for w in raw]
    out[-1] = max(1, out[-1] + total - sum(out))   # the total stays EXACTLY per WPM
    return out


def chunk_separators(text: str, chunks: List[str]) -> List[str]:
    """The whitespace that followed each chunk in the original text (so merged chunks keep line breaks)."""
    seps: List[str] = []
    pos = 0
    for i, ch in enumerate(chunks):
        at = text.find(ch, pos)
        if at < 0 or i == len(chunks) - 1:
            seps.append(" ")
            if at >= 0:
                pos = at + len(ch)
            continue
        end = at + len(ch)
        nxt = text.find(chunks[i + 1], end)
        gap = text[end:nxt] if nxt >= end else " "
        seps.append(gap if gap and not gap.strip() else " ")
        pos = end
    return seps


# ----------------------------------------------------------------------------- pipeline
class ChatPipeline:
    def __init__(self, engine: "ComboEngine", chat_id: int) -> None:
        self.engine = engine
        self.chat_id = chat_id
        self.pending: Deque[QueueItem] = deque()
        self.outbox: Deque[QueueItem] = deque()
        self.history: Deque[QueueItem] = deque(maxlen=5000)
        self.cursor_ns = 0
        self.paused = False
        self._pause_started = 0
        self.current: Optional[QueueItem] = None
        self.inflight: Optional[QueueItem] = None
        self._changed = asyncio.Event()
        self._outbox_evt = asyncio.Event()
        self._typist_task: Optional[asyncio.Task[None]] = None
        self._outbox_task: Optional[asyncio.Task[None]] = None
        self._start_run(now_ns())
        self._last_deliv = 0
        self._last_metrics = 0
        self.target_wpm = 0
        self.method = "words"
        self.bucket = TokenBucket(guard_config, chat_id < 0)     # groups / channels have negative ids
        self._epoch = 0                                           # bumped by drop_all: held items are discarded

    # ---- run / metrics bookkeeping
    def _start_run(self, t: int) -> None:
        self._run_start = t
        self._run_end = t
        self._run_units = 0.0
        self._run_words = 0
        self._run_target_ns = 0
        self._run_chunks = 0
        self._run_deliv_units = 0.0
        self._last_deliv = t

    def metrics(self) -> Dict[str, Any]:
        elapsed = self._run_end - self._run_start
        typing_wpm = self._run_units * 60e9 / elapsed if elapsed > 0 and self._run_units > 0 else 0.0
        d_el = self._last_deliv - self._run_start
        delivery_wpm = self._run_deliv_units * 60e9 / d_el if d_el > 0 and self._run_deliv_units > 0 else 0.0
        deviation = (elapsed - self._run_target_ns) / 1e6 if self._run_chunks else 0.0
        last_err = 0.0
        if self.history:
            last = self.history[-1]
            last_err = (last.dispatch_ns - (last.due_ns or last.deadline_ns)) / 1e6
        return {"chat_id": self.chat_id, "target_wpm": self.target_wpm, "method": self.method,
                "typing_wpm": round(typing_wpm, 1), "delivery_wpm": round(delivery_wpm, 1),
                "deviation_ms": round(deviation, 2), "last_error_ms": round(last_err, 2)}

    def _emit_metrics(self, force: bool = False) -> None:
        t = now_ns()
        if force or t - self._last_metrics > 250_000_000:
            self._last_metrics = t
            self.engine.emit("metrics", **self.metrics())

    def queue_groups(self) -> List[Dict[str, Any]]:
        groups: List[Dict[str, Any]] = []
        index: Dict[int, Dict[str, Any]] = {}
        for it in self.pending:
            g = index.get(it.group_id)
            if g is None:
                g = {"group_id": it.group_id, "preview": it.group_text[:90], "chunks": 0, "words": 0,
                     "media": it.media is not None}
                index[it.group_id] = g
                groups.append(g)
            g["chunks"] += 1
            g["words"] += it.words
        return groups[:200]

    def lag(self) -> int:
        return len(self.outbox) + (1 if self.inflight is not None else 0)

    def _emit_queue(self) -> None:
        self.engine.emit("queue", chat_id=self.chat_id, groups=self.queue_groups(), paused=self.paused,
                         lag=self.lag(), count=len(self.pending))

    def is_idle(self) -> bool:
        return not self.pending and not self.outbox and self.inflight is None

    # ---- enqueue
    def enqueue(self, items: List[QueueItem], lead_in_ns: int = 0) -> None:
        if not items:
            return
        t = now_ns()
        if not self.pending:
            self.cursor_ns = t + max(0, lead_in_ns)
            self._start_run(t)
        for it in items:
            it.start_ns = self.cursor_ns
            it.deadline_ns = self.cursor_ns + it.duration_ns
            self.cursor_ns = it.deadline_ns
            self.pending.append(it)
            if it.duration_ns > 0 and not it.gap:
                self.target_wpm = it.wpm
                self.method = it.method
        self._ensure_typist()
        self._emit_queue()

    def push_now(self, item: QueueItem) -> None:
        """Bypass the timeline (Ctrl+Enter): straight to the outbox."""
        t = now_ns()
        item.start_ns = item.deadline_ns = t
        self._dispatch(item)

    def _ensure_typist(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._typist_task is None or self._typist_task.done():
            self._typist_task = loop.create_task(self._typist())

    def _ensure_outbox(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._outbox_task is None or self._outbox_task.done():
            self._outbox_task = loop.create_task(self._outbox_loop())

    def _shift_all(self, delta: int) -> None:
        for it in self.pending:
            it.start_ns += delta
            it.deadline_ns += delta
        self.cursor_ns += delta

    # ---- typist
    async def _typist(self) -> None:
        try:
            while self.pending:
                self._changed.clear()
                if self.paused:
                    await self._changed.wait()
                    continue
                head = self.pending[0]
                lead = self._lead_for(head)
                due = head.deadline_ns - lead
                t = now_ns()
                if t - due > LATE_RESET_NS:
                    log.warning("Timeline late by %.1f s - resetting", (t - due) / 1e9)
                    self._shift_all(t - head.start_ns)
                    self.current = None
                    due = head.deadline_ns - lead
                elif t - due > LATE_SMOOTH_NS and head.duration_ns > 0:
                    # the app stalled for a moment: re-time the rest of the queue instead of firing the late chunks
                    # back-to-back (that is what looks like "2-3 messages in a second")
                    log.info("typist late by %.0f ms - re-timing the queue", (t - due) / 1e6)
                    self._shift_all(t - due)
                    due = head.deadline_ns - lead
                if head is not self.current:
                    self.current = head
                    self._announce(head)
                head.due_ns, head.lead_ns = due, lead
                self._changed.clear()
                if not await sleep_until_ns(due, self._changed):
                    if not self.pending:
                        break
                    continue
                if self.paused or not self.pending or self.pending[0] is not head:
                    continue
                late = now_ns() - due
                self.pending.popleft()
                self.current = None
                self._dispatch(head)
                if late > LATE_SMOOTH_NS and head.duration_ns > 0 and self.pending:
                    # woke up late (the app stalled DURING the sleep): keep the spacing of what follows
                    log.info("typist woke up %.0f ms late - re-timing the queue", late / 1e6)
                    self._shift_all(late)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("typist crashed for chat %s", self.chat_id)
        except asyncio.CancelledError:
            return
        finally:
            self.current = None
            if not self.pending:
                self._on_idle()

    def _lead_for(self, head: QueueItem) -> int:
        """Send the chunk this much BEFORE its deadline: the network needs that long, so it arrives exactly on time.
        Never more than half of the chunk's own typing time, so the order and the spacing stay intact."""
        if head.duration_ns <= 0 or head.gap or not self.engine.compensate:
            return 0
        return min(self.engine.comp_ns, head.duration_ns // 2)

    def _announce(self, head: QueueItem) -> None:
        if head.duration_ns <= 0 or head.gap:
            return
        self.engine.emit("typing_start", chat_id=self.chat_id, chunk_id=head.id, text=head.text,
                         t_start_ns=head.start_ns, duration_ns=head.duration_ns,
                         index=head.index, total=head.total)

    def _dispatch(self, item: QueueItem) -> None:
        t = now_ns()
        item.dispatch_ns = t
        self.history.append(item)
        if item.duration_ns > 0 and not item.gap:
            self._run_units += item.units
            self._run_words += item.words
            self._run_target_ns += item.duration_ns
            self._run_chunks += 1
            self._run_end = t + item.lead_ns
        self.engine.emit("echo", chat_id=self.chat_id, local_id=item.id, group_id=item.group_id,
                         text=item.text, media=item.media.paths if item.media else None,
                         reply_to=item.reply_to, thread_root=item.thread_root)
        self.outbox.append(item)
        self._outbox_evt.set()
        self._ensure_outbox()
        self._emit_queue()
        self._emit_metrics()

    def _on_idle(self) -> None:
        self.engine.emit("typing_end", chat_id=self.chat_id)
        if self._run_chunks:
            self.engine.stats.units += self._run_units
            self.engine.stats.active_ns += max(0, self._run_end - self._run_start)
            self.engine.stats.chunks += self._run_chunks
            self._run_units = 0.0
            self._run_chunks = 0
        self._emit_queue()
        self._emit_metrics(force=True)
        self.engine.emit("stats", **self.engine.stats.to_dict())

    # ---- outbox
    async def _outbox_loop(self) -> None:
        try:
            while True:
                while not self.outbox:
                    if not self.outbox and not self.pending:
                        return
                    self._outbox_evt.clear()
                    await self._outbox_evt.wait()
                    if not self.outbox and not self.pending:
                        return
                item = self.outbox.popleft()
                self.inflight = item
                self._emit_queue()
                try:
                    if await self._guard_gate(item) is None:          # stopped / flooded while waiting for a token
                        self.inflight = None
                        self._emit_queue()
                        continue
                    t_send = now_ns()
                    info = await self._send_with_retry(item)
                    if item.media is None:
                        self.engine.record_rtt(now_ns() - t_send)
                except FloodWait as fw:
                    self.inflight = None
                    self.engine.handle_flood(fw.seconds, failed=item)
                    continue
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.exception("send failed")
                    self.engine.emit("send_failed", chat_id=self.chat_id, local_id=item.id, error=str(exc) or type(exc).__name__)
                    self.drop_group(item.group_id)           # do not send the rest of a message that already has a hole
                else:
                    item.delivered_ns = now_ns()
                    self._on_delivered(item, info)
                finally:
                    self.inflight = None
                self._emit_queue()
        except asyncio.CancelledError:
            return

    # ---- endurance guard ("Vyderzhka")
    async def _guard_gate(self, item: QueueItem) -> Optional[QueueItem]:
        """Called right before a message is handed to the network.

        1. Endurance (FloodWait protection): a token is available -> go; the bucket is empty -> this chunk WAITS for the
           next token. Chunks are paced, never glued together: every message keeps the split you asked for. (In auto
           mode the chunk size is planned from the rate limit, so this wait almost never happens.)
        2. Emergency catch-up: only when the network is really behind (CATCHUP_BACKLOG chunks are waiting) the waiting
           chunks of the SAME message go out together, so the lag cannot grow without limit."""
        if item.media is not None:                                   # photos / files are never merged
            if guard_config.enabled:
                self.bucket.consume()
            return item
        if guard_config.enabled and not item.race_mode:
            epoch = self._epoch
            wait = self.bucket.wait_seconds()
            if wait > 0:                                             # pace: the chunk waits for its token, it is NOT merged
                await asyncio.sleep(wait)
                if item.cancelled or epoch != self._epoch:
                    self.engine.emit("send_cancelled", chat_id=self.chat_id, local_id=item.id)
                    return None
            self.bucket.consume()
        if len(self.outbox) >= CATCHUP_BACKLOG:                      # the network is really behind: send what waits together
            self._absorb(item)
        return item

    def _absorb(self, item: QueueItem) -> None:
        """Merge the already-typed chunks of the same message that wait behind `item` into it."""
        dropped: List[int] = []
        while self.outbox:
            nxt = self.outbox[0]
            if (nxt.media is not None or nxt.cancelled or nxt.group_id != item.group_id
                    or len(item.text) + len(item.sep_after) + len(nxt.text) > MAX_MERGED_CHARS):
                break
            self.outbox.popleft()
            item.text = item.text + item.sep_after + nxt.text
            item.sep_after = nxt.sep_after
            item.words += nxt.words
            item.units += nxt.units
            item.merged += 1 + nxt.merged
            dropped.append(nxt.id)
        if dropped:
            self.engine.stats.merged += len(dropped)
            self.engine.emit("echo_merge", chat_id=self.chat_id, keep_id=item.id, drop_ids=dropped, text=item.text)
            self._emit_queue()

    async def _send_with_retry(self, item: QueueItem) -> SentInfo:
        """Short retries only for a dropped connection (the request certainly did not go out). A timeout is NOT
        retried: the message may already be delivered and a retry would duplicate it. The whole outbox waits behind a
        retry, so the total wait is kept small (about 7 s)."""
        delay = 0.5
        for attempt in range(5):
            try:
                return await self.engine.transport.send(item)
            except (asyncio.TimeoutError, TimeoutError):
                raise
            except (ConnectionError, OSError) as exc:
                if item.cancelled or attempt == 4:
                    raise
                log.warning("connection error while sending (%s); retry in %.1fs", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 4.0)
        raise RuntimeError("unreachable")

    def _on_delivered(self, item: QueueItem, info: SentInfo) -> None:
        self._last_deliv = item.delivered_ns
        if item.duration_ns > 0:
            self._run_deliv_units += item.units
        st = self.engine.stats
        st.messages += 1
        st.words += item.words
        self.engine.emit("delivered", chat_id=self.chat_id, local_id=item.id, message=info.payload,
                         msg_id=info.msg_id)
        self._emit_metrics()

    # ---- controls
    def pause(self) -> None:
        if self.paused or not self.pending:
            return
        self.paused = True
        self._pause_started = now_ns()
        self._changed.set()
        self.engine.emit("typing_pause", chat_id=self.chat_id)
        self._emit_queue()

    def resume(self) -> None:
        if not self.paused:
            return
        self._shift_all(now_ns() - self._pause_started)   # the timeline moves by the pause length
        self.paused = False
        self.current = None                               # re-announce with shifted times
        self._changed.set()
        self._emit_queue()

    def remove_group(self, group_id: int) -> bool:
        if not any(it.group_id == group_id for it in self.pending):
            return False
        head_removed = self.pending[0].group_id == group_id
        kept: Deque[QueueItem] = deque()
        shift = 0
        for it in self.pending:
            if it.group_id == group_id:
                shift += it.duration_ns
                continue
            it.start_ns -= shift
            it.deadline_ns -= shift
            kept.append(it)
        self.cursor_ns -= shift
        self.pending = kept
        if not kept:
            self.paused = False
        elif head_removed and not self.paused:
            self._shift_all(now_ns() - kept[0].start_ns)
            self.current = None
        self._changed.set()
        self._emit_queue()
        return True

    def drop_all(self, reason: str) -> int:
        """Stop typing and delete everything that has not been sent yet."""
        dropped = 0
        self._epoch += 1
        for it in list(self.outbox):
            it.cancelled = True
            dropped += 1
            self.engine.emit("send_cancelled", chat_id=self.chat_id, local_id=it.id)
        self.outbox.clear()
        dropped += len(self.pending)
        self.pending.clear()
        self.current = None
        self.paused = False
        self._changed.set()
        self.engine.emit("typing_end", chat_id=self.chat_id)
        self._emit_queue()
        log.info("chat %s: dropped %d items (%s)", self.chat_id, dropped, reason)
        return dropped

    def drop_group(self, group_id: int) -> int:
        """Remove every unsent chunk of ONE message (used after a permanent send failure)."""
        dropped = 0
        for it in list(self.outbox):
            if it.group_id == group_id:
                it.cancelled = True
                self.outbox.remove(it)
                dropped += 1
                self.engine.emit("send_cancelled", chat_id=self.chat_id, local_id=it.id)
        keep = [it for it in self.pending if it.group_id != group_id]
        dropped += len(self.pending) - len(keep)
        if len(keep) != len(self.pending):
            self.pending.clear()
            self.pending.extend(keep)
            if self.current is not None and self.current.group_id == group_id:
                self.current = None
            self._changed.set()
            if not self.pending:
                self.engine.emit("typing_end", chat_id=self.chat_id)
        self._emit_queue()
        if dropped:
            log.info("chat %s: dropped %d unsent chunks of a failed message", self.chat_id, dropped)
        return dropped

    async def shutdown(self) -> None:
        self.pending.clear()
        self.outbox.clear()
        self._changed.set()
        self._outbox_evt.set()
        tasks = [t for t in (self._typist_task, self._outbox_task) if t is not None and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._typist_task = None
        self._outbox_task = None


# ----------------------------------------------------------------------------- engine
class ComboEngine:
    """All Combo queues of ONE account."""

    def __init__(self, slot: int, transport: Transport, sink: Sink, rng: Optional[random.Random] = None) -> None:
        self.slot = slot
        self.transport = transport
        self._sink = sink
        self.rng = rng or random.Random()
        self.pipelines: Dict[int, ChatPipeline] = {}
        self.stats = Stats()
        self.flood_until_ns = 0
        self._flood_task: Optional[asyncio.Task[None]] = None
        self._bg: Set["asyncio.Future[Any]"] = set()
        # network latency model: how long a message needs to reach Telegram (half of the round trip)
        self.compensate = True
        self.comp_ns = 0
        self._hint_ns = 0
        self._rtts: Deque[int] = deque(maxlen=9)
        self.last_rtt_ms = 0.0

    # ---- network latency (used to send chunks EARLY so they arrive on time)
    def latency_hint(self, ping_ms: float) -> None:
        """A measured MTProto ping (round trip, ms). Used until enough real sends have been measured."""
        self._hint_ns = int(min(max(ping_ms, 0.0), 900.0) * 1e6 / 2) if ping_ms > 0 else 0
        self._update_comp()

    def record_rtt(self, ns: int) -> None:
        self._rtts.append(max(0, ns))
        self.last_rtt_ms = ns / 1e6
        self._update_comp()

    def _update_comp(self) -> None:
        if len(self._rtts) >= 3:
            s = sorted(self._rtts)
            comp = s[len(s) // 2] // 2                 # half of the median round trip of real sends
        else:
            comp = self._hint_ns
        self.comp_ns = min(int(comp), 450_000_000) if self.compensate else 0

    def busy(self) -> bool:
        """True while any chat is typing or still sending (heavy downloads wait for a quiet moment)."""
        return any(not p.is_idle() for p in self.pipelines.values())

    # ---- infrastructure
    def emit(self, type_: str, **kw: Any) -> None:
        try:
            self._sink({"type": type_, "slot": self.slot, **kw})
        except Exception:  # noqa: BLE001
            log.exception("event sink failed for %s", type_)

    def spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    def pipeline(self, chat_id: int) -> ChatPipeline:
        p = self.pipelines.get(chat_id)
        if p is None:
            p = self.pipelines[chat_id] = ChatPipeline(self, chat_id)
        return p

    # ---- flood
    def flood_remaining(self) -> float:
        return max(0.0, (self.flood_until_ns - now_ns()) / 1e9)

    def is_blocked(self) -> bool:
        return self.flood_until_ns > now_ns()

    def handle_flood(self, seconds: int, failed: Optional[QueueItem] = None) -> None:
        seconds = max(1, int(seconds))
        log.warning("FloodWait %ss on account %s - dropping all queues", seconds, self.slot)
        self.flood_until_ns = now_ns() + seconds * 1_000_000_000
        factor = guard_config.after_flood()                        # learn: lower the message rate from now on
        self.emit("guard_tuned", per_minute=guard_config.effective_per_minute(False), factor=round(factor, 2))
        for p in self.pipelines.values():
            p.drop_all("flood")
        if failed is not None:
            failed.cancelled = True
            self.emit("send_failed", chat_id=failed.chat_id, local_id=failed.id, error=f"FloodWait {seconds}s")
        self.emit("flood", seconds=seconds, until_ns=self.flood_until_ns)
        if self._flood_task is not None and not self._flood_task.done():
            self._flood_task.cancel()
        self._flood_task = asyncio.ensure_future(self._flood_timer())

    async def _flood_timer(self) -> None:
        try:
            while True:
                rem = self.flood_remaining()
                if rem <= 0:
                    break
                self.emit("flood_tick", remaining=rem)
                await asyncio.sleep(min(1.0, rem))
            self.flood_until_ns = 0
            self.emit("flood_end")
        except asyncio.CancelledError:
            pass

    # ---- submitting
    def _blocked_result(self) -> SubmitResult:
        rem = self.flood_remaining()
        self.emit("flood_blocked", remaining=rem)
        return SubmitResult(False, "flood", 0, rem)

    def submit_text(self, chat_id: int, text: str, params: ComboParams, combo_on: bool,
                    reply_to: Optional[int] = None, thread_root: Optional[int] = None,
                    whole: bool = False) -> SubmitResult:
        """whole=True (Alt+Enter): this message is NOT split; it still waits its turn in the queue."""
        if self.is_blocked():
            return self._blocked_result()
        text = corrector.apply(text.strip())          # typo auto-correction BEFORE splitting
        if not text:
            return SubmitResult(False, "empty")
        p = params.normalized()
        group = next(_group_ids)
        lo, hi = p.min_words, p.max_words
        if combo_on and p.auto_size:
            limit = guard_config.effective_per_minute(chat_id < 0) if guard_config.enabled else 0.0
            lo, hi = auto_range(p.wpm, p.interval_s, limit)
        chunks = split_text(text, lo, hi, self.rng) if (combo_on and not whole) else [text]
        if not chunks:
            return SubmitResult(False, "empty")
        pipe = self.pipeline(chat_id)
        busy = not pipe.is_idle()                         # timeline or outbox occupied or currently in flight
        gap_item = False
        if len(chunks) > 1:
            if not busy and p.instant_first:
                # User preference: first chunk leaves instantly to hook the chat,
                # remaining chunks are typed with natural WPM delay.
                rest_durations = plan_durations(chunks[1:], p, self.rng)
                durations = [0] + rest_durations
            else:
                durations = plan_durations(chunks, p, self.rng)
        elif busy and combo_on:
            durations = [base_duration_ns(chunks[0], p)]  # queued: typed at the set WPM like everything in the queue
        elif busy:
            durations = [MIN_GAP_NS]                      # Combo off: plain send, but not in the same instant as the
            gap_item = True                               # message in front of it
        elif combo_on and not p.instant_single:
            durations = [base_duration_ns(chunks[0], p)]  # the user wants EVERY message typed at the set WPM
        else:
            durations = [0]                               # idle queue: a lone message leaves INSTANTLY
        seps = chunk_separators(text, chunks)
        items: List[QueueItem] = []
        for i, (chunk, dur) in enumerate(zip(chunks, durations)):
            target = reply_to if (i == 0 or p.reply_all) else None
            if thread_root is not None and target is None:
                target = thread_root
            items.append(QueueItem(
                id=next(_item_ids), group_id=group, chat_id=chat_id, text=chunk, duration_ns=dur,
                units=0.0 if gap_item else chunk_units(chunk, p.method), words=count_words(chunk), reply_to=target,
                gap=gap_item,
                thread_root=thread_root, group_text=text,
                wpm=p.wpm, method=p.method, index=i, total=len(chunks), sep_after=seps[i], race_mode=p.race_mode))
        lead_in = 0
        if combo_on and p.reaction_s > 0 and not self.pipeline(chat_id).pending:
            lead_in = int(p.reaction_s * 1e9 * self.rng.uniform(0.7, 1.3))      # a human needs a moment to react
        self.pipeline(chat_id).enqueue(items, lead_in_ns=lead_in)
        return SubmitResult(True, "", len(items))

    def submit_media(self, chat_id: int, paths: List[str], caption: str = "", as_album: bool = True,
                     reply_to: Optional[int] = None, thread_root: Optional[int] = None,
                     params: Optional[ComboParams] = None, combo_on: bool = False) -> SubmitResult:
        """A photo / file. With a caption (and Combo on) the caption is TYPED at the set WPM first (the typing panel
        shows it), then the photo leaves together with the caption."""
        if self.is_blocked():
            return self._blocked_result()
        if not paths:
            return SubmitResult(False, "empty")
        caption = corrector.apply(caption or "")
        pipe = self.pipeline(chat_id)
        busy = bool(pipe.pending)                          # behind a busy queue: wait for the turn, not the same instant
        cap = caption.strip()
        typed = bool(cap) and combo_on and params is not None
        p = params.normalized() if params is not None else ComboParams()
        item = QueueItem(
            id=next(_item_ids), group_id=next(_group_ids), chat_id=chat_id, text=cap,
            duration_ns=base_duration_ns(cap, p) if typed else (MIN_GAP_NS if busy else 0),
            units=chunk_units(cap, p.method) if typed else 0.0, words=count_words(caption),
            gap=(busy and not typed), wpm=p.wpm if typed else 0, method=p.method,
            media=MediaPayload(list(paths), as_album),
            reply_to=reply_to or thread_root, thread_root=thread_root,
            group_text=cap or "\U0001F4CE " + str(len(paths)))
        lead_in = 0
        if typed and p.reaction_s > 0 and not busy:
            lead_in = int(p.reaction_s * 1e9 * self.rng.uniform(0.7, 1.3))
        pipe.enqueue([item], lead_in_ns=lead_in)
        return SubmitResult(True, "", 1)

    def interject(self, chat_id: int, text: str, delay_s: float = 0.0) -> SubmitResult:
        """A trigger reply: stop typing in this chat, wait `delay_s`, send `text` AT ONCE, then carry on exactly where
        the typing stopped (the timeline is shifted by the pause)."""
        if self.is_blocked():
            return self._blocked_result()
        text = corrector.apply((text or "").strip())
        if not text:
            return SubmitResult(False, "empty")
        self.spawn(self._interject(chat_id, text, max(0.0, float(delay_s))))
        return SubmitResult(True, "", 1)

    async def _interject(self, chat_id: int, text: str, delay_s: float) -> None:
        pipe = self.pipeline(chat_id)
        paused_by_us = bool(pipe.pending) and not pipe.paused
        if paused_by_us:
            pipe.pause()
        try:
            await asyncio.sleep(delay_s)
            if not self.is_blocked():
                self.send_now(chat_id, text)
        finally:
            if paused_by_us:
                pipe.resume()

    def interject_split(self, chat_id: int, text: str, delay_s: float = 0.0,
                        wpm: int = 0, params: Optional[ComboParams] = None,
                        on_done: Optional[Callable[[], Any]] = None) -> SubmitResult:
        """Trigger reply with Combo chunking: finishes current line, pauses queue, chunks reply at set WPM, resumes queue."""
        if self.is_blocked():
            return self._blocked_result()
        text = corrector.apply((text or "").strip())
        if not text:
            return SubmitResult(False, "empty")
        self.spawn(self._interject_split(chat_id, text, max(0.0, float(delay_s)), wpm, params, on_done))
        return SubmitResult(True, "", 1)

    async def _interject_split(self, chat_id: int, text: str, delay_s: float,
                               wpm: int, params: Optional[ComboParams],
                               on_done: Optional[Callable[[], Any]] = None) -> None:
        pipe = self.pipeline(chat_id)
        # Finish current line if one is currently being typed
        if pipe.current is not None:
            cur_group = pipe.current.group_id
            while not self.is_blocked() and (
                (pipe.current is not None and pipe.current.group_id == cur_group)
                or any(it.group_id == cur_group for it in pipe.pending)
            ):
                await asyncio.sleep(0.04)
        paused_by_us = bool(pipe.pending) and not pipe.paused
        if paused_by_us:
            pipe.pause()
        try:
            if delay_s > 0:
                await asyncio.sleep(delay_s)
            if self.is_blocked():
                return

            p = (params.normalized() if params else ComboParams())
            if wpm > 0:
                p = ComboParams(
                    wpm=wpm, method=p.method, min_words=p.min_words, max_words=p.max_words,
                    humanize=p.humanize, interval_s=p.interval_s, humanize_pct=p.humanize_pct,
                    auto_size=p.auto_size, race_mode=p.race_mode,
                    burst_cadence=p.burst_cadence, punctuation_pause=p.punctuation_pause,
                    complex_word_delay=p.complex_word_delay, micro_jitter=p.micro_jitter,
                ).normalized()

            chunks = split_text(text, p.min_words, p.max_words, self.rng)
            if not chunks:
                chunks = [text]

            durations = plan_durations(chunks, p, self.rng)
            for i, (chunk, dur) in enumerate(zip(chunks, durations)):
                if self.is_blocked():
                    break
                self.emit("typing_start", chat_id=chat_id, chunk_id=0, text=chunk,
                          t_start_ns=now_ns(), duration_ns=dur, index=i, total=len(chunks))
                if dur > 0:
                    await asyncio.sleep(dur / 1e9)
                self.emit("typing_end", chat_id=chat_id)
                self.send_now(chat_id, chunk)
                if i < len(chunks) - 1:
                    await asyncio.sleep(0.06)
        finally:
            if paused_by_us:
                pipe.resume()
            if on_done:
                try:
                    res = on_done()
                    if asyncio.iscoroutine(res):
                        await res
                except Exception as e:
                    log.warning("interject_split on_done error: %s", e)

    def send_now(self, chat_id: int, text: str, reply_to: Optional[int] = None,
                 thread_root: Optional[int] = None) -> SubmitResult:
        """Ctrl+Enter: send immediately, bypassing Combo and the typing timeline."""
        if self.is_blocked():
            return self._blocked_result()
        text = corrector.apply(text.strip())
        if not text:
            return SubmitResult(False, "empty")
        item = QueueItem(id=next(_item_ids), group_id=next(_group_ids), chat_id=chat_id, text=text,
                         duration_ns=0, units=0.0, words=count_words(text), reply_to=reply_to or thread_root,
                         thread_root=thread_root, group_text=text)
        self.pipeline(chat_id).push_now(item)
        return SubmitResult(True, "", 1)

    # ---- controls
    def pause(self, chat_id: int) -> None:
        self.pipeline(chat_id).pause()

    def resume(self, chat_id: int) -> None:
        self.pipeline(chat_id).resume()

    def remove_group(self, chat_id: int, group_id: int) -> bool:
        return self.pipeline(chat_id).remove_group(group_id)

    def stop(self, chat_id: Optional[int] = None) -> None:
        """Instant stop: drop everything unsent. chat_id=None -> every chat of the account."""
        targets = list(self.pipelines.values()) if chat_id is None else [self.pipeline(chat_id)]
        for p in targets:
            p.drop_all("stop")

    async def shutdown(self) -> None:
        if self._flood_task is not None:
            self._flood_task.cancel()
        await asyncio.gather(*(p.shutdown() for p in self.pipelines.values()), return_exceptions=True)
        for t in list(self._bg):
            t.cancel()
        await asyncio.gather(*list(self._bg), return_exceptions=True)
