from __future__ import annotations

import asyncio
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import triggers as tr  # noqa: E402
from app.core.combo import ComboEngine, ComboParams, QueueItem, SentInfo  # noqa: E402
from app.core.guard import guard_config  # noqa: E402


# ------------------------------------------------------------------ matching
def test_equals_ignores_case_spaces_and_edge_punctuation():
    r = tr.Trigger("123", "123")
    for ok in ("123", " 123 ", "123!", "123.", "«123»", "123?!"):
        assert r.matches(ok), ok
    for bad in ("1234", "a123", "123 456", "", "   "):
        assert not r.matches(bad), bad


def test_contains_needs_a_whole_word():
    r = tr.Trigger("go", "ok", tr.MODE_CONTAINS)
    assert r.matches("давай go сейчас") and r.matches("GO!") and r.matches("let's go, now")
    assert not r.matches("gold") and not r.matches("ago")
    assert tr.Trigger("привет всем", "и тебе", tr.MODE_CONTAINS).matches("ну привет всем, как дела")


def test_starts_mode():
    r = tr.Trigger("/ping", "pong", tr.MODE_STARTS)
    assert r.matches("/ping") and r.matches("/PING now") and not r.matches("say /ping")


def test_most_exact_rule_wins():
    book = tr.TriggerBook()
    book.add("123", "contains-reply", tr.MODE_CONTAINS)
    book.add("123", "equals-reply", tr.MODE_EQUALS)
    assert book.match("123").reply == "equals-reply"
    assert book.match("смотри 123 тут").reply == "contains-reply"
    assert book.match("ничего") is None


# ------------------------------------------------------------------ the rule book
def test_book_add_update_remove_and_validation():
    b = tr.TriggerBook()
    assert b.add("123", "123") == (True, tr.OK_ADDED)
    assert b.add(" 123 ", "другое") == (True, tr.OK_UPDATED)           # the same trigger is stored once
    assert len(b) == 1 and b.rules()[0].reply == "другое"
    assert b.add("", "x") == (False, tr.ERR_EMPTY)
    assert b.add("x", "") == (False, tr.ERR_EMPTY)
    assert b.add("x", "y", "weird") == (False, tr.ERR_MODE)
    assert b.update(0, "321", "321", tr.MODE_EQUALS) == (True, tr.OK_UPDATED)
    assert b.update(5, "a", "b", tr.MODE_EQUALS) == (False, tr.ERR_INDEX)
    assert b.remove(0) and not b.remove(0)


def test_json_roundtrip_and_garbage():
    b = tr.TriggerBook([tr.Trigger("123", "123"), tr.Trigger("go", "ok", tr.MODE_CONTAINS)])
    again = tr.TriggerBook.from_json(b.to_json())
    assert again.rules() == b.rules()
    assert len(tr.TriggerBook.from_json("junk")) == 0
    assert len(tr.TriggerBook.from_json([1, None, {"trigger": "a"}, {"trigger": "a", "reply": "b"}])) == 1


def test_pick_delay():
    r = random.Random(1)
    for _ in range(200):
        assert 2.0 <= tr.pick_delay(2, 4, r) <= 4.0
    assert tr.pick_delay(4, 2, r) >= 2.0                                  # swapped bounds are fixed
    assert tr.pick_delay("x", None, r) >= 2.0                              # garbage -> 2-4 s
    assert tr.pick_delay(3, 3, r) == 3.0


def test_trigger_multi_replies_up_to_50_and_anti_repeat_last_5():
    # Can configure up to 50 response templates
    fifty_templates = [f"ответ номер {i}" for i in range(50)]
    t = tr.Trigger("триггер", replies=fifty_templates, wpm=350, delay_s=1.2)
    assert len(t.replies) == 50
    assert t.wpm == 350
    assert t.delay_s == 1.2

    # Truncates to 50 if more provided
    sixty_templates = [f"ответ {i}" for i in range(60)]
    t60 = tr.Trigger("тест", replies=sixty_templates)
    assert len(t60.replies) == 50

    # Test that pick_reply never repeats any of the last 7 sent replies
    history = []
    for _ in range(30):
        chosen = t.pick_reply()
        if len(history) >= 7:
            assert chosen not in history[-7:], f"Duplicate in last 7: {chosen} in {history[-7:]}"
        history.append(chosen)


# ------------------------------------------------------------------ the engine: stop, wait, answer, continue
class Rec:
    def __init__(self) -> None:
        self.sent: list = []

    async def send(self, item: QueueItem) -> SentInfo:
        self.sent.append((time.monotonic(), item.text))
        return SentInfo(msg_id=item.id)


def test_interject_pauses_the_typing_answers_and_continues():
    async def go():
        guard_config.update(enabled=False)
        rec = Rec()
        eng = ComboEngine(0, rec, lambda e: None, random.Random(1))
        p = ComboParams(wpm=300, min_words=2, max_words=2)                       # a chunk (2 words) every 0.4 s
        text = " ".join(f"w{i}" for i in range(20))                              # 10 chunks = 4.0 s
        t0 = time.monotonic()
        eng.submit_text(1, text, p, True)
        await asyncio.sleep(0.9)                                                  # typing is in progress
        n_before = len(rec.sent)
        eng.interject(1, "123", 0.6)                                              # the trigger fired: wait 0.6 s
        await asyncio.sleep(0.3)
        frozen = len(rec.sent)
        assert frozen <= n_before + 1                                             # the typing STOPPED
        for _ in range(300):
            if eng.pipeline(1).is_idle():
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        texts = [t for _, t in rec.sent]
        assert "123" in texts
        mine = [t for t in texts if t != "123"]
        assert " ".join(" ".join(mine).split()) == text                           # NOTHING lost, order kept
        # the answer left after the wait and the rest continued AFTER it (not before)
        t_answer = next(ts for ts, t in rec.sent if t == "123")
        later = [t for ts, t in rec.sent if ts > t_answer and t != "123"]
        assert later, "typing must continue after the answer"
        assert t_answer - t0 > 0.9 + 0.5                                          # it did wait
        total = rec.sent[-1][0] - t0
        assert 4.0 + 0.5 < total < 4.0 + 1.6, total                              # +~0.6 s pause, not more
        await eng.shutdown()
    asyncio.run(go())


def test_interject_on_an_idle_chat_just_waits_and_sends():
    async def go():
        guard_config.update(enabled=False)
        rec = Rec()
        eng = ComboEngine(0, rec, lambda e: None, random.Random(1))
        t0 = time.monotonic()
        eng.interject(1, "123", 0.5)
        await asyncio.sleep(1.0)
        assert [t for _, t in rec.sent] == ["123"] and rec.sent[0][0] - t0 >= 0.45
        await eng.shutdown()
    asyncio.run(go())


def test_interject_does_not_unpause_a_manual_pause():
    async def go():
        guard_config.update(enabled=False)
        rec = Rec()
        eng = ComboEngine(0, rec, lambda e: None, random.Random(1))
        eng.submit_text(1, " ".join(f"w{i}" for i in range(12)), ComboParams(wpm=300, min_words=2, max_words=2), True)
        await asyncio.sleep(0.3)
        eng.pipeline(1).pause()                                                    # the USER paused
        eng.interject(1, "123", 0.2)
        await asyncio.sleep(0.8)
        assert eng.pipeline(1).paused                                              # still paused
        assert "123" in [t for _, t in rec.sent]                                   # the answer still went out
        await eng.shutdown()
    asyncio.run(go())


def test_interject_split_chunks_reply():
    async def go():
        guard_config.update(enabled=False)
        rec = Rec()
        eng = ComboEngine(0, rec, lambda e: None, random.Random(1))
        done = []
        p = ComboParams(wpm=600, min_words=2, max_words=2)
        eng.interject_split(1, "one two three four", delay_s=0.0, wpm=600, params=p, on_done=lambda: done.append(True))
        await asyncio.sleep(0.5)
        assert len(done) == 1
        assert len(rec.sent) == 2  # 4 words split into 2-word chunks
        assert rec.sent[0][1] == "one two"
        assert rec.sent[1][1] == "three four"
        await eng.shutdown()
    asyncio.run(go())

