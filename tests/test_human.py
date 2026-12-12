"""Human-like delivery: automatic chunk size, message cadence, pacing (no gluing), instant only for 1-2 words."""
from __future__ import annotations

import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import (CATCHUP_BACKLOG, ComboEngine, ComboParams, QueueItem, SentInfo,  # noqa: E402
                            auto_range)
from app.core.guard import guard_config  # noqa: E402
from app.core.segmenter import count_words  # noqa: E402
from app.timers import now_ns  # noqa: E402


class Rec:
    async def send(self, item: QueueItem) -> SentInfo:
        return SentInfo(msg_id=item.id)


def words(n: int, tag: str = "w") -> str:
    return " ".join(f"{tag}{i}" for i in range(n))


# ------------------------------------------------------------------ auto size
def test_auto_range_follows_speed_and_rate_limit():
    assert auto_range(100, 1.3) == (2, 3)                       # slow typing: small messages
    lo300, hi300 = auto_range(300, 1.3)
    lo600, hi600 = auto_range(600, 1.3)
    assert 4 <= lo300 < hi300 <= 9 and lo600 > lo300 and hi600 > hi300
    # a strict rate limit (20 messages/min) forces a message every >= 3.45 s -> bigger messages
    assert auto_range(300, 1.3, 20.0)[0] > lo300
    # never below 2 words, never an empty range
    for wpm in (30, 60, 100, 300, 600):
        for iv in (0.5, 1.3, 4.0):
            lo, hi = auto_range(wpm, iv, 40.0)
            assert 2 <= lo < hi


def test_auto_mode_message_cadence_is_human_not_a_machine_gun():
    async def go():
        guard_config.update(enabled=True, burst=20, per_minute=40)
        guard_config.reset_penalty()
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(4))
        p = ComboParams(wpm=300, min_words=2, max_words=3, auto_size=True)           # the OLD 2-3 words would be ignored
        eng.submit_text(1, words(120), p, True)
        items = list(eng.pipeline(1).pending)
        total_s = sum(i.duration_ns for i in items) / 1e9
        rate = len(items) / total_s
        assert abs(total_s - 120 * 60 / 300) < 0.05                                  # the speed is still EXACT: 24 s
        assert rate <= 40 / 60 + 0.05, rate                                          # under the guard's sustained limit
        assert rate < 0.8, rate                                                      # ~0.6 messages/s, not 2 per second
        sizes = [i.words for i in items]
        assert min(sizes[:-1]) >= 4 and max(sizes) <= 14, sizes                      # real phrases, not 2-3 word crumbs
        await eng.shutdown()
        guard_config.update(enabled=False)
    asyncio.run(go())


def test_manual_mode_still_uses_the_range():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(4))
        p = ComboParams(wpm=300, min_words=2, max_words=3, auto_size=False)
        eng.submit_text(1, words(60), p, True)
        sizes = [i.words for i in eng.pipeline(1).pending]
        assert max(sizes) <= 3 and min(sizes[:-1]) >= 2, sizes
        await eng.shutdown()
    asyncio.run(go())


# ------------------------------------------------------------------ instant only for 1-2 words
def test_a_lone_message_on_an_idle_queue_is_instant_at_any_length():
    async def go():
        guard_config.update(enabled=False)
        for n in (1, 2, 3, 8):
            eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
            eng.submit_text(1, words(n), ComboParams(wpm=300, auto_size=True), True)
            it = list(eng.pipeline(1).pending)
            assert len(it) == 1 and it[0].duration_ns == 0, (n, it[0].duration_ns)      # fits one message: INSTANT
            await eng.shutdown()
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        eng.submit_text(1, words(3), ComboParams(wpm=300, auto_size=True, instant_single=False), True)
        assert abs(list(eng.pipeline(1).pending)[0].duration_ns / 1e9 - 3 * 0.2) < 0.01   # switch OFF: typed
        await eng.shutdown()
    asyncio.run(go())


# ------------------------------------------------------------------ the guard paces, it does not glue
def _chunk(group: int, text: str) -> QueueItem:
    return QueueItem(id=next_id(), group_id=group, chat_id=1, text=text, duration_ns=0, units=1.0, words=1)


_ids = iter(range(10_000, 99_999))


def next_id() -> int:
    return next(_ids)


def test_guard_waits_for_a_token_and_does_not_merge_small_backlogs():
    async def go():
        guard_config.update(enabled=True, burst=3, per_minute=120)               # 2 messages/s
        guard_config.reset_penalty()
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        pipe = eng.pipeline(1)
        pipe.bucket.wait_seconds()
        for _ in range(3):
            pipe.bucket.consume()                                                  # the bucket is empty
        item = _chunk(7, "первый")
        waiting = [_chunk(7, "второй"), _chunk(7, "третий")]                       # backlog < CATCHUP_BACKLOG
        pipe.outbox.extend(waiting)
        t0 = now_ns()
        got = await pipe._guard_gate(item)
        waited = (now_ns() - t0) / 1e9
        assert got is item and item.text == "первый" and item.merged == 0         # NOT glued with the next chunks
        assert len(pipe.outbox) == 2
        assert 0.3 < waited < 1.0, waited                                          # it paced: ~0.5 s for the next token
        await eng.shutdown()
        guard_config.update(enabled=False)
    asyncio.run(go())


def test_real_network_lag_still_merges_as_an_emergency():
    async def go():
        guard_config.update(enabled=False)
        eng = ComboEngine(0, Rec(), lambda e: None, random.Random(1))
        pipe = eng.pipeline(1)
        item = _chunk(7, "первый")
        pipe.outbox.extend(_chunk(7, f"хвост{i}") for i in range(CATCHUP_BACKLOG))
        got = await pipe._guard_gate(item)
        assert got is item and item.merged == CATCHUP_BACKLOG and "хвост0" in item.text and not pipe.outbox
        await eng.shutdown()
    asyncio.run(go())


def test_settings_migration_defaults_for_the_new_modes():
    from app.config import COMBO_DEFAULTS, sanitize_combo
    c = sanitize_combo({})
    assert c["auto_size"] is True and c["instant_single"] is True and c["rhythm"] is False and c["humanize"] is False
    assert c["method"] == "words"
    assert 0.5 <= c["interval_s"] <= 5.0
    assert sanitize_combo({"interval_s": 99})["interval_s"] == 5.0
    assert sanitize_combo({"interval_s": "bad"})["interval_s"] == COMBO_DEFAULTS["interval_s"]


def test_old_settings_get_the_realistic_defaults():
    import json
    import tempfile
    from pathlib import Path

    from app.config import Settings
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "settings.json"
        path.write_text(json.dumps({
            "accounts": {"1": {"combo": {"wpm": 298, "min_words": 2, "max_words": 4, "humanize": False,
                                         "show_typing": True}}},
            "presets": {"fast": {"wpm": 500, "humanize": False}}}), encoding="utf-8")
        s = Settings(path)
        c = s.combo_for(1, 5)
        assert c["wpm"] == 298 and c["min_words"] == 2 and c["max_words"] == 4        # the user's own values stay
        assert c["auto_size"] is True and c["humanize"] is False and c["rhythm"] is False and c["instant_single"] is True
        assert s.data["ver"] == 3 and "show_typing" not in json.dumps(s.data)
        assert s.data["presets"]["fast"]["humanize"] is False
