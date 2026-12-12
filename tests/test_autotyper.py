"""Unit tests for the AutoTyper engine."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.autotyper import AutoTyperEngine, fuzzy_similarity


def test_fuzzy_similarity():
    assert fuzzy_similarity("привет", "привет") == 1.0
    assert fuzzy_similarity("Привет!", "привет") == 1.0
    assert fuzzy_similarity("привет друг", "привет") >= 0.8
    assert fuzzy_similarity("совершенно другое", "привет") < 0.4


def test_typo_generator():
    eng = AutoTyperEngine(send_fn=lambda s: None)
    eng.config.typos_on = True
    eng.config.typo_chance = 100
    eng.config.max_word = 2
    eng.config.max_msg = 5

    sample = "прекрасная погода сегодня"
    mutated = eng.apply_typos(sample)
    assert mutated != sample
    assert len(mutated) > 0


def test_uniqueness_and_fuzzy_skip():
    sent_log = []
    eng = AutoTyperEngine(send_fn=sent_log.append)
    eng.templates = [
        "первая уникальная фраза",
        "вторая особая фраза",
        "третья строка текста",
        "четвертый вариант сообщения",
        "пятый отдельный шаблон",
    ]
    eng.config.order = "seq"
    eng._reset_order()
    eng.config.history_window_min = 7
    eng.config.history_window_max = 9
    eng.config.fuzzy_threshold = 0.75

    # Record manual input similar to 'вторая особая фраза'
    eng.record_manual_input("вторая особая фраза!")

    # Pick next lines
    line1 = eng.pick_next_line()
    assert line1 == "первая уникальная фраза"
    eng.recent_sent.append(line1)

    # Line 2 must be skipped because user manually typed it!
    line2 = eng.pick_next_line()
    assert line2 != "вторая особая фраза"
    assert line2 == "третья строка текста"


def test_at_least_7_lines_anti_repeat():
    eng = AutoTyperEngine(send_fn=lambda s: None)
    # Create 15 distinct templates
    eng.templates = [f"уникальная строка номер {i}" for i in range(15)]
    eng.config.order = "seq"
    eng._reset_order()
    eng.config.history_window_min = 7
    eng.config.history_window_max = 9

    # Generate 14 lines and record them
    for _ in range(7):
        line = eng.pick_next_line()
        assert line is not None
        eng.recent_sent.append(line)

    # Now the next picked line must NOT be in the last 7 sent lines!
    next_line = eng.pick_next_line()
    assert next_line is not None
    assert next_line not in list(eng.recent_sent)[-7:]


def test_next_line_with_typos():
    sent = []
    eng = AutoTyperEngine(send_fn=sent.append)
    eng.templates = ["тестовый шаблон для проверки генерации"]
    eng.running = True
    eng.config.typos_on = False

    res = eng.next_line_with_typos()
    assert res == "тестовый шаблон для проверки генерации"
    assert "тестовый шаблон для проверки генерации" in eng.recent_sent

    # If paused, returns None
    eng.pause()
    assert eng.next_line_with_typos() is None
    eng.resume()

    # If queue is too long, returns None
    eng.get_queue_len_fn = lambda: 5
    assert eng.next_line_with_typos() is None


if __name__ == "__main__":
    test_fuzzy_similarity()
    print("test_fuzzy_similarity passed")
    test_typo_generator()
    print("test_typo_generator passed")
    test_uniqueness_and_fuzzy_skip()
    print("test_uniqueness_and_fuzzy_skip passed")
    test_at_least_7_lines_anti_repeat()
    print("test_at_least_7_lines_anti_repeat passed")
    test_next_line_with_typos()
    print("test_next_line_with_typos passed")
    print("All autotyper tests passed successfully!")
