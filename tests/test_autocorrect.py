from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import autocorrect as ac  # noqa: E402
from app.core.autocorrect import (AutoCorrector, Rule, RuleBook, apply_autocorrect, apply_case,  # noqa: E402
                                  corrector, parse_line)

R = [Rule("пирвет", "привет"), Rule("тоесть", "то есть"), Rule("щас", "сейчас")]


def fix(text: str, rules=R) -> str:
    return apply_autocorrect(text, rules)


# ---------------------------------------------------------------- case handling
def test_lowercase():
    assert fix("пирвет друг") == "привет друг"


def test_uppercase_stays_uppercase():
    assert fix("ПИРВЕТ друг") == "ПРИВЕТ друг"


def test_capitalized_stays_capitalized():
    assert fix("Пирвет друг") == "Привет друг"


def test_mixed_case_uses_stored_form():
    assert fix("пИрвет") == "привет"


def test_uppercase_multiword_right():
    assert fix("ТОЕСТЬ да") == "ТО ЕСТЬ да"
    assert fix("Тоесть да") == "То есть да"
    assert fix("тоесть да") == "то есть да"


def test_stored_capital_is_kept_for_lowercase_typo():
    assert apply_autocorrect("я из москва", [Rule("москва", "Москва")]) == "я из Москва"


def test_apply_case_single_uppercase_letter_counts_as_capitalized():
    assert apply_case("Щ", "сейчас") == "Сейчас"


# ---------------------------------------------------------------- whole words / punctuation
def test_punctuation_around_word_is_kept():
    assert fix("пирвет, как дела? пирвет!") == "привет, как дела? привет!"
    assert fix("(пирвет) «щас»") == "(привет) «сейчас»"


def test_substring_is_not_touched():
    assert fix("приветствие пирветик") == "приветствие пирветик"
    assert apply_autocorrect("пирвет", [Rule("пир", "пир!")]) == "пирвет"


def test_several_occurrences():
    assert fix("пирвет пирвет ПИРВЕТ Пирвет") == "привет привет ПРИВЕТ Привет"


def test_hyphen_and_apostrophe_words():
    rules = [Rule("dont", "don't"), Rule("както", "как-то"), Rule("don't", "do not")]
    assert apply_autocorrect("i dont know", rules) == "i don't know"
    assert apply_autocorrect("както так", rules) == "как-то так"
    assert apply_autocorrect("I don't", rules) == "I do not"


def test_no_chains():
    rules = [Rule("aaa", "bbb"), Rule("bbb", "ccc")]
    assert apply_autocorrect("aaa bbb", rules) == "bbb ccc"


# ---------------------------------------------------------------- protected parts
def test_links_mentions_hashtags_code_untouched():
    t = "пирвет https://пирвет.com/пирвет @пирвет #пирвет mail@пирвет.ru `пирвет` пирвет"
    assert fix(t) == "привет https://пирвет.com/пирвет @пирвет #пирвет mail@пирвет.ru `пирвет` привет"


def test_code_block_untouched():
    t = "пирвет\n```\nпирвет щас\n```\nщас"
    assert fix(t) == "привет\n```\nпирвет щас\n```\nсейчас"


def test_text_without_rules_or_empty():
    assert fix("") == ""
    assert apply_autocorrect("пирвет", []) == "пирвет"


# ---------------------------------------------------------------- RuleBook
def test_rulebook_add_and_duplicate_updates():
    b = RuleBook()
    assert b.add("пирвет", "привет") == (True, ac.OK_ADDED)
    assert b.add("ПИРВЕТ", "приветик") == (True, ac.OK_UPDATED)      # duplicate (any case) updates
    assert len(b) == 1 and b.rules()[0].right == "приветик"


def test_rulebook_rejects_bad_rules():
    b = RuleBook()
    assert b.add("", "x") == (False, ac.ERR_EMPTY)
    assert b.add("x", "") == (False, ac.ERR_EMPTY)
    assert b.add("Привет", "привет") == (False, ac.ERR_SAME)          # wrong == right (ignoring case)
    assert b.add("два слова", "x") == (False, ac.ERR_MULTIWORD)
    assert b.add("при!вет", "x") == (False, ac.ERR_BADCHARS)
    assert len(b) == 0


def test_rulebook_update_remove():
    b = RuleBook([Rule("a1", "b1"), Rule("a2", "b2")])
    assert b.update(0, "a1", "новое") == (True, ac.OK_UPDATED)
    assert b.update(0, "a2", "x") == (False, ac.ERR_EXISTS)
    assert b.update(9, "a", "b") == (False, ac.ERR_INDEX)
    assert b.remove(0) is True and b.remove(5) is False
    assert [r.wrong for r in b.rules()] == ["a2"]


def test_unlimited_rules():
    b = RuleBook()
    for i in range(3000):
        assert b.add(f"слово{i}", f"верно{i}")[0]
    assert len(b) == 3000


def test_bulk_import():
    b = RuleBook()
    text = "пирвет = привет\nщас -> сейчас\nтоесть → то есть\n# комментарий\n\nбезразделителя\nпирвет = привет\nабв = абв"
    added, updated, skipped = b.add_bulk(text)
    assert (added, updated) == (3, 1)
    assert [(s[0], s[2]) for s in skipped] == [(6, ac.ERR_NO_SEPARATOR), (8, ac.ERR_SAME)]


def test_parse_line():
    assert parse_line("a = b") == ("a", "b")
    assert parse_line("a -> b = c") == ("a", "b = c")
    assert parse_line("нет") is None


# ---------------------------------------------------------------- persistence
def test_json_roundtrip_and_garbage():
    b = RuleBook([Rule("пирвет", "привет"), Rule("щас", "сейчас")])
    data = json.loads(json.dumps(b.to_json(), ensure_ascii=False))
    b2 = RuleBook.from_json(data)
    assert b2.rules() == b.rules()
    assert len(RuleBook.from_json("garbage")) == 0
    assert len(RuleBook.from_json([1, None, {"wrong": "a"}, {"wrong": "x", "right": "y"}])) == 1


def test_settings_file_persistence_and_corrupt_file():
    from app.config import Settings
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "settings.json"
        s = Settings(path)
        book = RuleBook([Rule("пирвет", "привет")])
        s.set("autocorrect", book.to_json())
        s.save()
        s2 = Settings(path)
        assert RuleBook.from_json(s2.get("autocorrect")).rules() == book.rules()
        path.write_text("{ broken", encoding="utf-8")                  # corrupt file must not crash
        s3 = Settings(path)
        assert s3.get("autocorrect") == []


def test_old_settings_with_show_typing_are_migrated():
    from app.config import Settings
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "settings.json"
        path.write_text(json.dumps({
            "accounts": {"1": {"combo": {"wpm": 250, "show_typing": True}, "chats": {"5": {"show_typing": False}}}},
            "presets": {"fast": {"wpm": 500, "show_typing": True}}}), encoding="utf-8")
        s = Settings(path)
        assert "show_typing" not in json.dumps(s.data)
        assert s.combo_for(1, 5)["wpm"] == 250


# ---------------------------------------------------------------- speed / thread safety
def test_5000_rules_fast():
    rules = [Rule(f"ошибка{i}", f"верно{i}") for i in range(5000)]
    mapping = {r.wrong.casefold(): r.right for r in rules}
    words = [f"ошибка{random.Random(1).randint(0, 4999)}" if i % 5 == 0 else "обычное" for i in range(500)]
    text = " ".join(words)
    t0 = time.perf_counter()
    out = ac.correct_with_map(text, mapping)
    dt = (time.perf_counter() - t0) * 1000
    assert "верно" in out and dt < 50, dt


def test_corrector_swap_is_atomic():
    c = AutoCorrector()
    c.set_rules(R)
    assert c.apply("пирвет") == "привет"
    c.set_rules([])
    assert c.apply("пирвет") == "пирвет"


# ---------------------------------------------------------------- integration with the Combo engine
def test_engine_uses_corrected_text():
    from app.core.combo import ComboEngine, ComboParams
    from app.core.selftest import FakeTransport

    async def go():
        corrector.set_rules(R)
        try:
            eng = ComboEngine(0, FakeTransport(), lambda e: None, random.Random(1))
            eng.submit_text(1, "ПИРВЕТ друг, тоесть щас я приду и пирвет всем", ComboParams(wpm=600, min_words=2, max_words=3), True)
            joined = " ".join(i.text for i in eng.pipeline(1).pending)
            assert "ПРИВЕТ" in joined and "то есть" in joined and "сейчас" in joined and "пирвет" not in joined.lower()
            eng.submit_text(2, "щас", ComboParams(wpm=300), False)          # Combo off -> still corrected
            assert [i.text for i in eng.pipeline(2).pending] == ["сейчас"]
            eng.send_now(3, "Пирвет")                                       # Ctrl+Enter -> still corrected
            assert [i.text for i in eng.pipeline(3).outbox] == ["Привет"]   # goes straight to the outbox
            await eng.shutdown()
        finally:
            corrector.clear()
    asyncio.run(go())
