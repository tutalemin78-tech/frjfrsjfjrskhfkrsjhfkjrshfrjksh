"""Random stress test of the queue: messages of every length are submitted at random moments while the queue is busy.

Invariants that must ALWAYS hold (these are exactly what "a message flew out at a random moment" would break):
  1. strict FIFO: chunks leave in submission order (message by message, chunk by chunk);
  2. every message with more than Y words is split into 2+ chunks; nothing is lost or duplicated;
  3. nothing leaves earlier than its typing time: dispatch(b) - dispatch(a) >= duration(b), for EVERY neighbour pair;
  4. a message that was queued behind a busy queue is never instant (it is typed at the set WPM);
  5. only a message submitted to an EMPTY queue may leave instantly.
"""
from __future__ import annotations

import asyncio
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import ComboEngine, ComboParams, QueueItem, SentInfo, auto_range  # noqa: E402
from app.core.guard import guard_config  # noqa: E402
from app.core.segmenter import count_words  # noqa: E402

TOL_MS = 30.0     # scheduler jitter of a loaded PC; a real "flew out early" bug shows gaps near 0 ms


class Rec:
    async def send(self, item: QueueItem) -> SentInfo:
        return SentInfo(msg_id=item.id)


def make_message(rnd: random.Random, idx: int) -> str:
    n = rnd.choice([1, 1, 2, 3, 4, 5, 6, 8, 11, 14])
    return " ".join(f"m{idx}w{i}" for i in range(n))


async def run_stress(seed: int, x: int, y: int, wpm: int, n_msgs: int, instant_single: bool = True,
                     auto: bool = False) -> None:
    guard_config.update(enabled=False)
    rnd = random.Random(seed)
    eng = ComboEngine(0, Rec(), lambda e: None, random.Random(seed))
    p = ComboParams(wpm=wpm, min_words=x, max_words=y, instant_single=instant_single, auto_size=auto)
    if auto:
        x, y = auto_range(wpm, p.interval_s, 0.0)           # the guard is off in this test: only the interval counts
    submitted = []                                       # (idx, text, busy_at_submit, combo_on)
    for i in range(n_msgs):
        text = make_message(rnd, i)
        combo_on = rnd.random() > 0.15                   # a few messages are sent with Combo OFF
        busy = bool(eng.pipeline(1).pending)
        eng.submit_text(1, text, p, combo_on)
        submitted.append((i, text, busy, combo_on))
        await asyncio.sleep(rnd.choice([0.0, 0.02, 0.1, 0.3, 0.6]))       # the user keeps typing meanwhile
    end = time.monotonic() + 60
    while not eng.pipeline(1).is_idle() and time.monotonic() < end:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)
    hist = list(eng.pipeline(1).history)
    await eng.shutdown()

    # 1+2. FIFO, nothing lost / duplicated, long messages are split
    got: dict = {}
    order = []
    for it in hist:
        idx = int(it.text.split("w")[0][1:])
        got.setdefault(idx, []).append(it.text)
        order.append(idx)
    assert order == sorted(order), ("FIFO broken", seed, order)
    for idx, text, busy, combo_on in submitted:
        assert " ".join(" ".join(got[idx]).split()) == text, ("text changed", seed, idx)
        if combo_on and count_words(text) > y:
            assert len(got[idx]) >= 2, ("long message not split", seed, text)
        if not combo_on or count_words(text) <= y:
            assert len(got[idx]) == 1

    # 3. never earlier than the typing time
    for a, b in zip(hist, hist[1:]):
        gap = (b.dispatch_ns - a.dispatch_ns) / 1e6
        assert gap >= b.duration_ns / 1e6 - TOL_MS, ("left too early", seed, a.text, b.text, gap, b.duration_ns / 1e6)

    # 4+5. instant only on an empty queue
    first_of = {}
    for it in hist:
        idx = int(it.text.split("w")[0][1:])
        first_of.setdefault(idx, it)
    for idx, text, busy, combo_on in submitted:
        it = first_of[idx]
        if it.duration_ns == 0:
            assert not busy, ("INSTANT message behind a busy queue", seed, text)
            assert not combo_on or count_words(text) <= y                                # a lone message only
        if busy and combo_on and count_words(text) <= y:
            expect = count_words(text) * 60e9 / wpm
            assert abs(it.duration_ns - expect) < 1e6 or it.gap, ("queued message not typed at WPM", seed, text)


def test_stress_random_queue_a():
    asyncio.run(run_stress(11, 2, 3, 600, 18))


def test_stress_random_queue_b():
    asyncio.run(run_stress(12, 1, 2, 600, 18))


def test_stress_random_queue_c():
    asyncio.run(run_stress(13, 3, 5, 600, 16))


def test_stress_every_message_typed_when_instant_single_is_off():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=3, instant_single=False, rhythm=False)
        t0 = time.perf_counter_ns()
        eng.submit_text(1, "привет", p, True)                    # idle queue, but the user wants it typed too
        end = time.monotonic() + 5
        while not eng.pipeline(1).is_idle() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        h = eng.pipeline(1).history
        assert len(h) == 1 and abs((h[0].dispatch_ns - t0) / 1e6 - 200) < 25          # 1 word at 300 WPM = 0.2 s
        await eng.shutdown()
    asyncio.run(go())


def test_media_behind_a_busy_queue_waits_its_turn():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=2, rhythm=False)
        eng.submit_text(1, "раз два три четыре пять шесть", p, True)
        eng.submit_media(1, ["a.png"], "")
        end = time.monotonic() + 8
        while not eng.pipeline(1).is_idle() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        h = eng.pipeline(1).history
        assert h[-1].media is not None and (h[-1].dispatch_ns - h[-2].dispatch_ns) / 1e6 >= 270
        await eng.shutdown()
    asyncio.run(go())


def test_stress_auto_size_mode():
    asyncio.run(run_stress(21, 2, 3, 300, 14, auto=True))


def test_stress_auto_size_fast():
    asyncio.run(run_stress(22, 2, 3, 600, 12, auto=True))
