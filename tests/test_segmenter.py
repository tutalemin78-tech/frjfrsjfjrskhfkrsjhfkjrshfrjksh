from __future__ import annotations

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.segmenter import STOP_CYR, STOP_EN, count_words, detect_lang, grapheme_len, split_text  # noqa: E402

PLAIN = ("apple banana cherry grape lemon mango melon olive peach pear plum berry "
         "quince lime fig date guava kiwi papaya orange").split()


def norm(s: str) -> str:
    return " ".join(s.split())


def rng(seed: int = 7) -> random.Random:
    return random.Random(seed)


def last_word(chunk: str) -> str:
    return chunk.split()[-1].strip(".,;:!?…\"'«»()").lower()


def test_empty_text():
    assert split_text("", 2, 3) == []
    assert split_text("   \n ", 2, 3) == []


def test_short_text_not_split():
    assert split_text("Привет, как дела", 2, 4, rng()) == ["Привет, как дела"]


def test_exactly_y_words_not_split():
    assert len(split_text("one two three", 1, 3, rng())) == 1


def test_content_preserved_russian():
    t = "Вчера я пошёл в магазин и купил хлеб, молоко и сыр, потому что дома ничего не осталось к ужину."
    chunks = split_text(t, 2, 4, rng())
    assert norm(" ".join(chunks)) == norm(t)
    assert len(chunks) > 1


def test_content_preserved_english():
    t = "I went to the store yesterday and bought some bread, milk and cheese because we had nothing left."
    assert norm(" ".join(split_text(t, 2, 3, rng()))) == norm(t)


def test_content_preserved_ukrainian():
    t = "Вчора я пішов до магазину і купив хліб, молоко та сир, бо вдома нічого не залишилося на вечерю."
    chunks = split_text(t, 2, 4, rng())
    assert norm(" ".join(chunks)) == norm(t)
    assert detect_lang("їжак") == "uk"


def test_mixed_languages():
    t = "Сегодня meeting в офисе at five, потом going домой and cooking вкусный ужин for friends."
    chunks = split_text(t, 2, 3, rng())
    assert norm(" ".join(chunks)) == norm(t)


def test_size_bounds_plain_words():
    t = " ".join(PLAIN * 3)
    for seed in range(20):
        chunks = split_text(t, 2, 3, rng(seed))
        assert norm(" ".join(chunks)) == norm(t)
        for c in chunks:
            assert 2 <= count_words(c) <= 4


def test_fixed_size_when_x_equals_y():
    t = " ".join(PLAIN[:12])
    chunks = split_text(t, 3, 3, rng())
    assert [count_words(c) for c in chunks] == [3, 3, 3, 3]


def test_size_is_random_within_range():
    t = " ".join(PLAIN * 4)
    sizes = set()
    for seed in range(15):
        sizes.update(count_words(c) for c in split_text(t, 2, 4, rng(seed))[:-1])
    assert sizes <= {2, 3, 4} and len(sizes) >= 2


def test_no_weak_word_at_chunk_end_ru():
    t = "Я знаю что ты не придёшь на встречу потому что у тебя много дел и работа за городом по выходным"
    chunks = split_text(t, 2, 3, rng())
    for c in chunks[:-1]:
        assert last_word(c) not in STOP_CYR, c


def test_no_weak_word_at_chunk_end_en():
    t = "We will go to the park and then we will walk along the river with our friends from the city"
    for seed in range(10):
        chunks = split_text(t, 2, 3, rng(seed))
        for c in chunks[:-1]:
            assert last_word(c) not in STOP_EN, c


def test_no_weak_word_at_chunk_end_uk():
    t = "Я знаю що ти не прийдеш на зустріч тому що у тебе багато справ і робота за містом по вихідних"
    for c in split_text(t, 2, 3, rng())[:-1]:
        assert last_word(c) not in STOP_CYR, c


def test_number_with_unit_stays_together():
    t = "Я купил 10 кг яблок и 5 литров молока вчера утром в магазине"
    for seed in range(10):
        for c in split_text(t, 1, 2, rng(seed)):
            words = c.split()
            for num, unit in (("10", "кг"), ("5", "литров")):
                if num in words:
                    assert unit in words


def test_hyphenated_word_is_atomic():
    t = "кто-нибудь когда-нибудь объяснит мне почему это так странно и по-другому работает сегодня"
    for c in split_text(t, 1, 2, rng()):
        assert not c.startswith("-") and not c.endswith("-")
    assert norm(" ".join(split_text(t, 1, 2, rng()))) == norm(t)


def test_url_is_atomic():
    t = "посмотри вот тут https://example.com/a/b?c=d&e=f пожалуйста и скажи мне свое мнение сразу же"
    chunks = split_text(t, 1, 2, rng())
    assert any("https://example.com/a/b?c=d&e=f" in c.split() for c in chunks)


def test_mentions_and_hashtags_atomic():
    t = "привет @some_user посмотри на #hashtag_one и на #another_tag сегодня вечером пожалуйста"
    chunks = split_text(t, 1, 2, rng())
    joined = " ".join(chunks)
    assert "@some_user" in joined and "#hashtag_one" in joined
    for c in chunks:
        for tok in c.split():
            assert not tok.startswith(("@", "#")) or tok.lstrip("@#").startswith(("some_user", "hashtag_one", "another_tag"))


def test_quoted_text_not_split():
    t = "Он сказал «я скоро приду домой» и ушёл очень быстро не оглядываясь назад совсем"
    chunks = split_text(t, 2, 4, rng())
    assert any("«я скоро приду домой»" in c for c in chunks)


def test_parentheses_not_split():
    t = "Мы поехали на дачу (вместе с друзьями) в субботу утром очень рано"
    chunks = split_text(t, 2, 4, rng())
    assert any("(вместе с друзьями)" in c for c in chunks)


def test_emoji_kept_and_graphemes_counted():
    t = "привет 😀 как дела 👨‍👩‍👧 сегодня 🎉 будем отмечать праздник все вместе дома"
    chunks = split_text(t, 2, 3, rng())
    assert norm(" ".join(chunks)) == norm(t)
    assert grapheme_len("👨‍👩‍👧") == 1
    assert grapheme_len("a😀b") == 3


def test_newlines_preserved():
    t = "первая строка\nвторая строка"
    assert split_text(t, 1, 4, rng()) == [t]
    chunks = split_text("раз два три\nчетыре пять шесть\nсемь восемь девять", 3, 3, rng())
    assert [c.replace("\n", " ") for c in chunks] == ["раз два три", "четыре пять шесть", "семь восемь девять"]


def test_code_block_atomic():
    t = "смотри код ```print(1)\nprint(2)\nprint(3)``` и скажи что думаешь об этом сейчас"
    chunks = split_text(t, 1, 2, rng())
    assert any("```print(1)\nprint(2)\nprint(3)```" in c for c in chunks)


def test_punctuation_stays_with_previous_word():
    t = "Привет , как дела ? Всё хорошо — спасибо ! Увидимся завтра , ладно ?"
    for c in split_text(t, 2, 3, rng()):
        assert c[0] not in ",.?!—"


def test_cut_prefers_punctuation():
    t = "Сегодня хорошая погода, поэтому мы пойдём гулять. Завтра будет дождь, значит останемся дома."
    hits = 0
    for seed in range(20):
        chunks = split_text(t, 2, 5, rng(seed))
        hits += sum(1 for c in chunks[:-1] if c.rstrip()[-1] in ",.")
    assert hits > 20


def test_tail_not_tiny():
    t = " ".join(PLAIN[:10])
    for seed in range(20):
        chunks = split_text(t, 2, 3, rng(seed))
        assert count_words(chunks[-1]) >= 2


def test_name_and_surname_together():
    t = "Вчера приходил Иван Петров к нам домой и принёс подарок для всей семьи"
    for seed in range(10):
        for c in split_text(t, 1, 2, rng(seed)):
            if "Иван" in c:
                assert "Петров" in c


def test_adjective_noun_together_with_morphology():
    pytest.importorskip("pymorphy3")
    t = "Мы увидели красивый дом на холме и большую собаку у ворот рядом с новым забором"
    text_ok = False
    for seed in range(10):
        chunks = split_text(t, 2, 3, rng(seed))
        assert norm(" ".join(chunks)) == norm(t)
        text_ok = True
    assert text_ok


def test_long_text_invariants():
    base = "Это довольно длинное предложение, которое мы используем для проверки работы алгоритма, и оно содержит запятые. "
    t = base * 30
    chunks = split_text(t, 3, 5, rng())
    assert norm(" ".join(chunks)) == norm(t)
    assert all(count_words(c) >= 1 for c in chunks)
    assert max(count_words(c) for c in chunks) <= 7


def test_deterministic_with_seed():
    t = " ".join(PLAIN * 3)
    assert split_text(t, 2, 4, rng(3)) == split_text(t, 2, 4, rng(3))


def test_invalid_range_is_handled():
    t = " ".join(PLAIN[:8])
    chunks = split_text(t, 5, 2, rng())
    assert norm(" ".join(chunks)) == norm(t)


def test_count_words():
    assert count_words("привет, мир !") == 2
    assert count_words("😀") == 1
    assert count_words("") == 0


# ======================================================================================
# MANDATORY RULE: the word "я" is never alone and never ends a chunk (except as the last
# word of the whole text, and then it is glued to the previous word).
# ======================================================================================
from app.core.segmenter import MANDATORY_RULES, is_ya  # noqa: E402


def _ya_ok(text: str, chunks: list) -> None:
    """Check all invariants of the rule for one split result."""
    assert chunks, text
    assert norm(" ".join(chunks)) == norm(text), (text, chunks)          # nothing lost
    if len(chunks) > 1:
        for c in chunks:
            assert not all(is_ya(w) for w in c.split()), ("lone я", text, chunks)
        for c in chunks[:-1]:
            assert not is_ya(c.split()[-1]), ("chunk ends with я", text, chunks)
    tokens = text.split()
    if len(tokens) > 1 and is_ya(tokens[-1]) and len(chunks) > 1:
        assert len(chunks[-1].split()) >= 2, ("final я is alone", text, chunks)


def test_ya_rule_is_declared_and_locked():
    assert "no_lone_ya" in MANDATORY_RULES


@pytest.mark.parametrize("word,expected", [("я", True), ("Я", True), ("я,", True), ("(я)", True), ("«Я!»", True),
                                           ("я-то", False), ("яблоко", False), ("мы", False), ("я.", True)])
def test_is_ya(word, expected):
    assert is_ya(word) is expected


def test_ya_at_start_goes_with_next_word():
    ch = split_text("я пошёл домой потому что устал", 1, 1, rng())
    assert not any(c.strip().lower() == "я" for c in ch)
    assert ch[0].split()[:2] == ["я", "пошёл"]


def test_ya_in_the_middle_moves_to_next_chunk():
    for seed in range(40):
        ch = split_text("мы долго думали и потом я решил что пора идти домой", 2, 3, rng(seed))
        _ya_ok("мы долго думали и потом я решил что пора идти домой", ch)


def test_ya_last_word_is_glued_to_previous():
    ch = split_text("это был я", 1, 1, rng())
    assert ch == ["это", "был я"]                      # "я" is not alone; it is glued to "был"
    ch = split_text("долго я думал а потом понял что это сделал я", 2, 3, rng(3))
    assert ch[-1].split()[-1] == "я" and len(ch[-1].split()) >= 2
    _ya_ok("долго я думал а потом понял что это сделал я", ch)


def test_ya_repeated_stay_together():
    ch = split_text("я я я", 1, 1, rng())
    assert ch == ["я я я"]
    ch = split_text("ну я я я не знаю что делать вообще", 1, 2, rng(2))
    _ya_ok("ну я я я не знаю что делать вообще", ch)


def test_ya_with_punctuation_and_case():
    for text in ["Кто там? Я. Открой дверь пожалуйста", "(я) думаю что Я прав и я пойду", "Я! Я! Я! Вот это да",
                 "так сказал я, и никто не спорил", "это не я, это он"]:
        for seed in range(25):
            _ya_ok(text, split_text(text, 1, 2, rng(seed)))


def test_ya_hyphenated_is_not_the_word_ya():
    ch = split_text("я-то знаю", 1, 1, rng())
    assert ch == ["я-то", "знаю"]


def test_ya_ukrainian_text():
    t = "я думаю що це правильно і я це зроблю завтра бо я так вирішив"
    for seed in range(25):
        _ya_ok(t, split_text(t, 2, 3, rng(seed)))


def test_ya_only_text_is_sent_as_is():
    assert split_text("я", 2, 3, rng()) == ["я"]
    assert split_text("Я", 1, 1, rng()) == ["Я"]


def test_ya_with_newlines():
    t = "привет\nя пришёл\nя ушёл и я вернулся\nэто был я"
    for seed in range(25):
        _ya_ok(t, split_text(t, 1, 2, rng(seed)))


@pytest.mark.parametrize("xy", [(1, 1), (1, 2), (2, 2), (2, 3), (2, 4), (3, 5)])
def test_ya_ranges(xy):
    t = "я пошёл в магазин и я купил хлеб а потом я вернулся домой потому что я устал и это был я"
    for seed in range(30):
        _ya_ok(t, split_text(t, xy[0], xy[1], rng(seed)))


def test_ya_property_1000_random_texts():
    vocab = ["я", "Я", "я,", "(я)", "Я!", "я.", "я-то", "яблоко", "и", "в", "на", "не", "что", "как", "потому",
             "пошёл", "думаю", "домой", "магазин", "hello", "world", "the", "of", "10", "кг", "—", "Иван", "Петров",
             "это", "был", "сделал", "быстро", "очень", "красивый", "дом", "😀", "ok", "завтра", "вчера"]
    r = random.Random(20260101)
    for i in range(1000):
        n = r.randint(1, 25)
        words = []
        for _ in range(n):
            w = r.choice(vocab)
            if r.random() < 0.35:
                w = r.choice(["я", "Я", "я,", "Я."])
            words.append(w)
        sep = r.choice([" ", " ", " ", "\n"])
        text = sep.join(words)
        x = r.randint(1, 4)
        y = x + r.randint(0, 3)
        _ya_ok(text, split_text(text, x, y, random.Random(i)))
