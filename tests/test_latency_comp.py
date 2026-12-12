"""Tests for latency compensation, timeline spacing, and reaction delays."""
from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.combo import ComboEngine, ComboParams, QueueItem, SentInfo
from app.core.guard import guard_config
from app.timers import now_ns


class DummyTransport:
    async def send(self, item: QueueItem) -> SentInfo:
        return SentInfo(msg_id=item.id)


def make_words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_late_wakeup_does_not_cause_burst():
    """Ensure that chunks on the timeline maintain spacing and do not fire simultaneously."""
    guard_config.update(enabled=False)
    tr = DummyTransport()
    eng = ComboEngine(0, tr, lambda e: None, random.Random(42))
    p = ComboParams(wpm=120, min_words=2, max_words=3)
    eng.submit_text(1, make_words(20), p, combo_on=True)

    pipe = eng.pipeline(1)
    items = list(pipe.pending)
    assert len(items) >= 4

    # Deadlines must be strictly sequential with positive gaps
    deadlines = [it.deadline_ns for it in items]
    gaps = [deadlines[i + 1] - deadlines[i] for i in range(len(deadlines) - 1)]
    assert all(gap >= 50_000_000 for gap in gaps), f"Burst spacing detected: {[g / 1e6 for g in gaps]} ms"

    pipe.pending.clear()
    pipe.outbox.clear()


if __name__ == "__main__":
    test_late_wakeup_does_not_cause_burst()
    print("Test 1 (anti-burst) passed!")
    test_reaction_delay_applied_on_new_burst()
    print("Test 2 (reaction delay) passed!")


def test_reaction_delay_applied_on_new_burst():
    """When reaction_s > 0, the first item on an empty queue is delayed by reaction_s."""
    guard_config.update(enabled=False)
    tr = DummyTransport()
    eng = ComboEngine(0, tr, lambda e: None, random.Random(7))
    p = ComboParams(wpm=300, min_words=2, max_words=4, reaction_s=1.0)

    t0 = now_ns()
    eng.submit_text(1, make_words(10), p, combo_on=True)

    pipe = eng.pipeline(1)
    items = list(pipe.pending)
    assert items

    first_start = items[0].start_ns
    lead_diff_ms = (first_start - t0) / 1e6
    assert lead_diff_ms >= 650, f"Reaction delay was not applied: {lead_diff_ms:.1f} ms"

    pipe.pending.clear()
    pipe.outbox.clear()


if __name__ == "__main__":
    test_late_wakeup_does_not_cause_burst()
    print("Test 1 (anti-burst) passed!")
    test_reaction_delay_applied_on_new_burst()
    print("Test 2 (reaction delay) passed!")
