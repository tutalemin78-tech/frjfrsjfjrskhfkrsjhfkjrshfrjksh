from __future__ import annotations

import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import (ComboEngine, ComboParams, FloodWait, QueueItem, SentInfo,  # noqa: E402
                            chunk_separators)
from app.core.guard import GuardConfig, TokenBucket, guard_config  # noqa: E402
from app.core.segmenter import split_text  # noqa: E402

S = 1_000_000_000


# ---------------------------------------------------------------- token bucket (virtual time, instant)
def test_bucket_burst_then_rate():
    cfg = GuardConfig(burst=5, per_minute=60)             # 1 token / second
    b = TokenBucket(cfg, False)
    t = 10 * S
    for _ in range(5):                                    # the burst goes out at once
        assert b.wait_seconds(t) == 0.0
        b.consume(t)
    w = b.wait_seconds(t)
    assert 0.99 < w <= 1.0                                # then one per second
    assert b.wait_seconds(t + S) == 0.0


def test_bucket_refill_is_capped():
    cfg = GuardConfig(burst=5, per_minute=60)
    b = TokenBucket(cfg, False)
    b.wait_seconds(0)
    for _ in range(5):
        b.consume(0)
    b.wait_seconds(1000 * S)                              # a long idle time never exceeds the burst
    assert b.tokens is not None and b.tokens <= 5.0 + 1e-9


def test_groups_are_stricter():
    cfg = GuardConfig(burst=20, per_minute=40, group_factor=0.5)
    assert cfg.rate_per_s(True) == cfg.rate_per_s(False) / 2
    assert cfg.capacity(True) == cfg.capacity(False) / 2


def test_penalty_after_flood_and_recovery():
    cfg = GuardConfig(per_minute=40)
    t = 100 * S
    assert cfg.penalty(t) == 1.0
    cfg.after_flood(t)
    assert abs(cfg.penalty(t) - 0.8) < 1e-9
    for _ in range(10):
        cfg.after_flood(t)
    assert cfg.penalty(t) == 0.5                          # never lower than x0.5
    assert abs(cfg.penalty(t + 150 * S) - 0.75) < 1e-6    # heals over time (+0.5 per 5 minutes)
    assert cfg.penalty(t + 400 * S) == 1.0
    cfg.reset_penalty()
    assert cfg.penalty(t) == 1.0


def test_config_update_is_clamped():
    cfg = GuardConfig()
    cfg.update(burst=1000, per_minute=1)
    assert (cfg.burst, cfg.per_minute) == (60, 6)
    cfg.update(enabled=False)
    assert cfg.enabled is False


# ---------------------------------------------------------------- chunk separators
def test_separators_keep_line_breaks():
    text = "раз два три\nчетыре пять шесть"
    chunks = split_text(text, 3, 3, random.Random(1))
    assert chunks == ["раз два три", "четыре пять шесть"]
    assert chunk_separators(text, chunks) == ["\n", " "]


# ---------------------------------------------------------------- engine: the guard merges instead of stopping
class Recorder:
    def __init__(self, flood_at: int = 0):
        self.sent: list[tuple[float, str, int]] = []
        self.flood_at = flood_at
        self.t0 = 0.0

    async def send(self, item: QueueItem) -> SentInfo:
        n = len(self.sent) + 1
        if self.flood_at and n == self.flood_at:
            self.flood_at = 0
            raise FloodWait(2)
        self.sent.append((asyncio.get_running_loop().time(), item.text, item.words))
        return SentInfo(msg_id=n)


def words_text(n: int) -> str:
    base = "один два три четыре пять шесть семь восемь девять десять".split()
    return " ".join(base[i % 10] for i in range(n))


async def wait_idle(eng: ComboEngine, chat: int, timeout: float = 30.0) -> None:
    pipe = eng.pipeline(chat)
    end = asyncio.get_running_loop().time() + timeout
    while not pipe.is_idle() and asyncio.get_running_loop().time() < end:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)


def test_engine_merges_and_loses_nothing():
    async def go():
        guard_config.update(enabled=True, burst=4, per_minute=30)        # 0.5 msg/s
        guard_config.reset_penalty()
        events: list = []
        tr = Recorder()
        eng = ComboEngine(0, tr, events.append, random.Random(3))
        text = words_text(60)
        p = ComboParams(wpm=600, min_words=1, max_words=2)               # 60 words = 6 s of typing, ~40 messages
        eng.submit_text(7, text, p, True)
        planned = len(eng.pipeline(7).pending)
        await wait_idle(eng, 7)
        sent_texts = [t for _, t, _ in tr.sent]
        assert " ".join(" ".join(sent_texts).split()) == text            # nothing lost, order kept
        assert sum(w for _, _, w in tr.sent) == 60                       # all words delivered
        assert len(tr.sent) < planned * 0.5, (len(tr.sent), planned)     # far fewer messages than chunks
        assert eng.stats.merged > 0
        merges = [e for e in events if e["type"] == "echo_merge"]
        assert merges and all(e["drop_ids"] for e in merges)
        # delivered rate stays under the limit after the burst (0.5/s + burst 4 over ~6.5 s)
        assert len(tr.sent) <= 4 + 0.5 * 7 + 2, len(tr.sent)
        await eng.shutdown()
    asyncio.run(go())


def test_engine_guard_off_sends_every_chunk():
    async def go():
        guard_config.update(enabled=False)
        events: list = []
        tr = Recorder()
        eng = ComboEngine(0, tr, events.append, random.Random(3))
        eng.submit_text(7, words_text(30), ComboParams(wpm=600, min_words=1, max_words=2), True)
        planned = len(eng.pipeline(7).pending)
        await wait_idle(eng, 7)
        assert len(tr.sent) == planned and eng.stats.merged == 0
        await eng.shutdown()
        guard_config.update(enabled=True)
    asyncio.run(go())


def test_merge_only_within_one_message():
    async def go():
        guard_config.update(enabled=True, burst=3, per_minute=30)
        guard_config.reset_penalty()
        tr = Recorder()
        eng = ComboEngine(0, tr, lambda e: None, random.Random(3))
        p = ComboParams(wpm=600, min_words=1, max_words=1)
        for i in range(6):                                                # six SEPARATE short messages
            eng.submit_text(7, f"сообщение номер {i}", p, True)
        await wait_idle(eng, 7, 40)
        texts = [t for _, t, _ in tr.sent]
        # chunks of different messages are never glued together
        for t in texts:
            assert t.count("сообщение") <= 1, texts
        await eng.shutdown()
    asyncio.run(go())


def test_stop_cancels_a_held_item():
    async def go():
        guard_config.update(enabled=True, burst=2, per_minute=6)         # very slow refill
        guard_config.reset_penalty()
        events: list = []
        tr = Recorder()
        eng = ComboEngine(0, tr, events.append, random.Random(3))
        eng.submit_text(7, words_text(40), ComboParams(wpm=600, min_words=1, max_words=1), True)
        await asyncio.sleep(1.5)                                          # burst used, the next item is held
        before = len(tr.sent)
        eng.stop(7) if hasattr(eng, "stop") else eng.pipeline(7).drop_all("test")
        await asyncio.sleep(12)                                           # longer than the token wait
        assert len(tr.sent) == before, (before, len(tr.sent))
        await eng.shutdown()
        guard_config.update(burst=20, per_minute=40)
    asyncio.run(go())


def test_flood_lowers_the_limit_and_drops_queues():
    async def go():
        guard_config.update(enabled=False)                                # isolate the flood path
        guard_config.reset_penalty()
        events: list = []
        tr = Recorder(flood_at=2)
        eng = ComboEngine(0, tr, events.append, random.Random(3))
        eng.submit_text(7, words_text(20), ComboParams(wpm=600, min_words=1, max_words=1), True)
        await asyncio.sleep(2.5)
        assert any(e["type"] == "guard_tuned" for e in events)
        assert guard_config.penalty() < 1.0
        n = len(tr.sent)
        await asyncio.sleep(3)                                            # queue was dropped: nothing arrives later
        assert len(tr.sent) == n
        await eng.shutdown()
        guard_config.reset_penalty()
        guard_config.update(enabled=True)
    asyncio.run(go())


# ---------------------------------------------------------------- stability: slow network, failures, retries
class Flaky:
    """Transport with a configurable behaviour per call: latency, errors."""

    def __init__(self, latency: float = 0.0, fail_calls=None):
        self.latency = latency
        self.fail_calls = dict(fail_calls or {})          # call number (1-based) -> exception instance
        self.calls = 0
        self.sent: list[str] = []

    async def send(self, item: QueueItem) -> SentInfo:
        self.calls += 1
        if self.latency:
            await asyncio.sleep(self.latency)
        exc = self.fail_calls.get(self.calls)
        if exc is not None:
            raise exc
        self.sent.append(item.text)
        return SentInfo(msg_id=self.calls)


def test_slow_network_merges_instead_of_lagging():
    """RTT 0.5 s, a chunk every 0.1 s: the old FIFO built a lag of 30+ chunks and then flushed it in a burst."""
    async def go():
        guard_config.update(enabled=False)                # catch-up merging works even without the guard
        events: list = []
        tr = Flaky(latency=0.5)
        eng = ComboEngine(0, tr, events.append, random.Random(2))
        text = words_text(40)
        t0 = asyncio.get_running_loop().time()
        eng.submit_text(7, text, ComboParams(wpm=600, min_words=1, max_words=1), True)
        planned = len(eng.pipeline(7).pending)
        await wait_idle(eng, 7, 30)
        elapsed = asyncio.get_running_loop().time() - t0
        assert " ".join(" ".join(tr.sent).split()) == text                     # nothing lost, order kept
        assert len(tr.sent) < planned / 2, (len(tr.sent), planned)             # far fewer round trips
        assert max(e["lag"] for e in events if e["type"] == "queue") <= 9      # the lag does not grow
        assert elapsed < 8.0, elapsed                                          # ~4 s typing + a little, NOT 20 s
        await eng.shutdown()
    asyncio.run(go())


def test_permanent_failure_drops_only_the_rest_of_that_message():
    async def go():
        guard_config.update(enabled=False)
        events: list = []
        tr = Flaky(fail_calls={3: RuntimeError("boom")})
        eng = ComboEngine(0, tr, events.append, random.Random(2))
        a = " ".join(f"a{i}" for i in range(1, 13))
        b = " ".join(f"b{i}" for i in range(1, 5))
        p = ComboParams(wpm=600, min_words=1, max_words=2)
        eng.submit_text(7, a, p, True)
        eng.submit_text(7, b, p, True)
        await wait_idle(eng, 7, 20)
        sent = " ".join(tr.sent).split()
        assert [w for w in sent if w.startswith("b")] == ["b1", "b2", "b3", "b4"]       # the next message is fine
        a_words = [w for w in sent if w.startswith("a")]
        assert 0 < len(a_words) < 12 and "a12" not in a_words                             # no half-sent message
        assert sum(1 for e in events if e["type"] == "send_failed") == 1
        assert not eng.pipeline(7).pending and not eng.pipeline(7).outbox
        await eng.shutdown()
    asyncio.run(go())


def test_connection_error_is_retried_timeout_is_not():
    async def go():
        guard_config.update(enabled=False)
        events: list = []
        tr = Flaky(fail_calls={1: ConnectionError("down"), 2: ConnectionError("down")})
        eng = ComboEngine(0, tr, events.append, random.Random(2))
        eng.submit_text(7, "привет", ComboParams(wpm=300), False)
        await wait_idle(eng, 7, 10)
        assert tr.sent == ["привет"] and tr.calls == 3                  # 2 failures, then delivered ONCE
        tr2 = Flaky(fail_calls={1: asyncio.TimeoutError()})
        eng2 = ComboEngine(0, tr2, events.append, random.Random(2))
        eng2.submit_text(8, "привет", ComboParams(wpm=300), False)
        await wait_idle(eng2, 8, 10)
        assert tr2.calls == 1 and tr2.sent == []                        # no retry => no duplicate message
        assert any(e["type"] == "send_failed" for e in events)
        await eng.shutdown()
        await eng2.shutdown()
    asyncio.run(go())
