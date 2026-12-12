from __future__ import annotations

import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import (ComboEngine, ComboParams, FloodWait, QueueItem, SentInfo,  # noqa: E402
                            base_duration_ns, plan_durations)
from app.core.selftest import FakeTransport, make_text  # noqa: E402


def test_duration_words_method():
    p = ComboParams(wpm=300)
    assert base_duration_ns("one two three", p) == 600_000_000          # 3 words at 300 WPM = 0.6 s
    assert base_duration_ns("one", ComboParams(wpm=600)) == 100_000_000  # 600 WPM = 0.1 s per word


def test_duration_standard_method():
    p = ComboParams(wpm=60, method="standard")
    assert base_duration_ns("abcd", p) == 5 * 12_000_000_000 // 60       # (len+1)*12/WPM


def test_humanize_keeps_total_exact():
    p = ComboParams(wpm=200, humanize=True)
    chunks = ["a b", "c d e", "f g", "h i j"]
    base = sum(base_duration_ns(c, p) for c in chunks)
    assert sum(plan_durations(chunks, p, random.Random(1))) == base


def test_params_clamped():
    assert ComboParams(wpm=9999).normalized().wpm == 600
    assert ComboParams(wpm=1).normalized().wpm == 30
    assert ComboParams(min_words=5, max_words=2).normalized().max_words == 5


class Flooding(FakeTransport):
    async def send(self, item: QueueItem) -> SentInfo:
        raise FloodWait(3)


def test_timeline_and_order():
    async def go():
        tr = FakeTransport()
        eng = ComboEngine(0, tr, lambda e: None, random.Random(1))
        p = ComboParams(wpm=600, min_words=2, max_words=3)
        eng.submit_text(1, make_text(30), p, True)
        pipe = eng.pipeline(1)
        ids = [i.id for i in pipe.pending]
        for _ in range(200):
            if pipe.is_idle():
                break
            await asyncio.sleep(0.05)
        assert tr.delivered == ids
        for a, b in zip(list(pipe.history), list(pipe.history)[1:]):
            assert b.start_ns == a.deadline_ns
        await eng.shutdown()
    asyncio.run(go())


def test_queue_is_continuous_across_messages():
    async def go():
        eng = ComboEngine(0, FakeTransport(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=3)
        eng.submit_text(1, make_text(10), p, True)
        eng.submit_text(1, make_text(10, 2), p, True)
        items = list(eng.pipeline(1).pending)
        for a, b in zip(items, items[1:]):
            assert b.start_ns == a.deadline_ns
        await eng.shutdown()
    asyncio.run(go())


def test_flood_drops_everything_and_blocks():
    async def go():
        events = []
        eng = ComboEngine(0, Flooding(), events.append, random.Random(1))
        p = ComboParams(wpm=600, min_words=1, max_words=2)
        eng.submit_text(1, make_text(40), p, True)
        eng.submit_text(2, make_text(40), p, True)
        await asyncio.sleep(0.5)
        assert eng.is_blocked()
        assert all(not pl.pending and not pl.outbox for pl in eng.pipelines.values())
        assert not eng.submit_text(1, "hello", p, True).ok
        assert any(e["type"] == "flood" and e["seconds"] == 3 for e in events)
        await eng.shutdown()
    asyncio.run(go())


def test_single_message_is_instant():
    async def go():
        eng = ComboEngine(0, FakeTransport(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=3)
        eng.submit_text(1, "hi there", p, True)
        await asyncio.sleep(0.05)
        it = eng.pipeline(1).history[-1]
        assert (it.dispatch_ns - it.deadline_ns) / 1e6 < 5
        assert it.duration_ns == 0
        await eng.shutdown()
    asyncio.run(go())


def test_remove_group_shifts_timeline():
    async def go():
        eng = ComboEngine(0, FakeTransport(), lambda e: None, random.Random(1))
        p = ComboParams(wpm=30, min_words=2, max_words=2)
        eng.submit_text(1, make_text(8), p, True)
        eng.submit_text(1, make_text(8, 2), p, True)
        pipe = eng.pipeline(1)
        second = [i for i in pipe.pending][-1].group_id
        first_end = [i for i in pipe.pending if i.group_id != second][-1].deadline_ns
        assert pipe.remove_group(second)
        assert all(i.group_id != second for i in pipe.pending)
        assert pipe.cursor_ns == first_end
        eng.stop()
        await eng.shutdown()
    asyncio.run(go())
