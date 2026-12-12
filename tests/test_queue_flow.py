"""Smooth, WPM-true delivery: queue behaviour, rhythm and stalls."""
from __future__ import annotations

import asyncio
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import (MIN_GAP_NS, ComboEngine, ComboParams, QueueItem, SentInfo,  # noqa: E402
                            base_duration_ns, plan_durations, rhythm_weight)
from app.core.guard import guard_config  # noqa: E402

NS = 1_000_000_000


class Rec:
    async def send(self, item: QueueItem) -> SentInfo:
        return SentInfo(msg_id=item.id)


def gaps_ms(eng: ComboEngine, chat: int) -> list:
    h = [i.dispatch_ns for i in eng.pipeline(chat).history]
    return [(b - a) / 1e6 for a, b in zip(h, h[1:])]


async def idle(eng: ComboEngine, chat: int, timeout: float = 30.0) -> None:
    end = time.monotonic() + timeout
    while not eng.pipeline(chat).is_idle() and time.monotonic() < end:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.15)


# ------------------------------------------------------------------ the reported bug: bursts behind a busy queue
def test_short_messages_behind_a_busy_queue_are_typed_not_thrown_in():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=2, rhythm=False)
        eng.submit_text(1, "один два три четыре пять шесть семь восемь", p, True)     # 8 words = 1.6 s
        for t in ("ага", "ну да", "потом"):                                            # 1 + 2 + 1 words: all <= Y
            eng.submit_text(1, t, p, True)
        await idle(eng, 1)
        h = eng.pipeline(1).history
        assert len(h) == 4 + 3
        # every queued message waits for the previous one and is typed at 300 WPM (0.2 s per word)
        g = gaps_ms(eng, 1)
        assert min(g) > 150, g                                  # NEVER two messages in the same instant
        assert abs(g[-3] - 200) < 25 and abs(g[-2] - 400) < 25 and abs(g[-1] - 200) < 25, g
        await eng.shutdown()
    asyncio.run(go())


def test_lone_message_on_an_idle_queue_is_instant():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        t0 = time.perf_counter_ns()
        eng.submit_text(1, "привет", ComboParams(wpm=100), True)
        await idle(eng, 1, 3)
        h = eng.pipeline(1).history
        assert len(h) == 1 and (h[0].dispatch_ns - t0) / 1e6 < 5, (h[0].dispatch_ns - t0) / 1e6
        await eng.shutdown()
    asyncio.run(go())


def test_plain_messages_behind_a_busy_queue_get_a_gap():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=2, rhythm=False)
        eng.submit_text(1, "раз два три четыре пять шесть", p, True)                   # 1.2 s
        for t in ("a", "b", "c"):
            eng.submit_text(1, t, p, False)                                             # Combo OFF
        await idle(eng, 1)
        g = gaps_ms(eng, 1)
        assert min(g) >= MIN_GAP_NS / 1e6 - 30, g                                       # never the same instant
        assert all(i.units == 0.0 for i in eng.pipeline(1).history if i.gap)            # not counted as typing speed
        await eng.shutdown()
    asyncio.run(go())


def test_queued_message_continues_the_timeline_without_pause():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=3, max_words=3, rhythm=False)
        eng.submit_text(1, " ".join(f"a{i}" for i in range(9)), p, True)               # 3 chunks of 3 words
        eng.submit_text(1, " ".join(f"b{i}" for i in range(9)), p, True)               # queued behind it
        await idle(eng, 1)
        g = gaps_ms(eng, 1)
        assert len(g) == 5 and all(abs(x - 600) < 30 for x in g), g                    # 0.6 s between ALL chunks
        await eng.shutdown()
    asyncio.run(go())


# ------------------------------------------------------------------ rhythm
def test_rhythm_keeps_the_total_exact_and_follows_the_text():
    p = ComboParams(wpm=300, method="words", rhythm=True)
    chunks = ["да", "интернационализация конституционного", "ну, а потом.", "ок"]
    dur = plan_durations(chunks, p, random.Random(1))
    assert sum(dur) == sum(base_duration_ns(c, p) for c in chunks)                      # EXACT total
    assert dur[1] > dur[0] and dur[1] > dur[3]                                          # long words take longer
    assert plan_durations(chunks, p, random.Random(99)) == dur                          # deterministic (no randomness)


def test_rhythm_off_and_humanize_totals():
    chunks = ["раз два", "три четыре", "пять шесть"]
    p_off = ComboParams(wpm=300, rhythm=False, humanize=False)
    assert plan_durations(chunks, p_off, random.Random(1)) == [base_duration_ns(c, p_off) for c in chunks]
    p_h = ComboParams(wpm=300, rhythm=True, humanize=True)
    for seed in range(20):
        d = plan_durations(chunks, p_h, random.Random(seed))
        assert sum(d) == sum(base_duration_ns(c, p_h) for c in chunks) and min(d) > 0


def test_punctuation_adds_a_breath():
    assert rhythm_weight("привет.") > rhythm_weight("привет")
    assert rhythm_weight("привет,") > rhythm_weight("привет")
    assert rhythm_weight("привет.") > rhythm_weight("привет,")
    assert rhythm_weight("«привет.»") > rhythm_weight("«привет»")


# ------------------------------------------------------------------ a stall of the app must not become a burst
def test_stall_does_not_fire_late_chunks_back_to_back():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=2, rhythm=False)               # a chunk every 0.4 s
        eng.submit_text(1, " ".join(f"w{i}" for i in range(20)), p, True)               # 10 chunks = 4 s
        await asyncio.sleep(1.0)
        time.sleep(0.45)                                                                # the whole loop freezes (UI hiccup)
        await idle(eng, 1)
        g = gaps_ms(eng, 1)
        assert len(g) == 9 and min(g) > 330, g                                          # no burst after the stall
        await eng.shutdown()
    asyncio.run(go())
