"""Tests for lisan.core.align.split_translation / split_text."""
from __future__ import annotations

import pytest

from lisan.core.align import split_text, split_translation
from lisan.models import Chunk


def chunks(*texts: str, durations: list[float] | None = None) -> list[Chunk]:
    out, t = [], 0.0
    for i, tx in enumerate(texts):
        d = durations[i] if durations else 1.0
        out.append(Chunk(start=t, end=t + d, text=tx, word_start=i, word_end=i + 1))
        t += d
    return out


class TestSplitTranslation:
    @pytest.mark.parametrize("n", [1, 2, 3, 4, 7])
    def test_always_exactly_n(self, n):
        src = chunks(*["some source words here"] * n)
        out = split_translation("une phrase traduite assez longue pour être coupée en morceaux "
                                "plusieurs fois sans problème", src, "fr")
        assert len(out) == n
        assert all(out)

    def test_proportional(self):
        src = chunks("a short one", "this is a much much longer source chunk with many words")
        out = split_translation(" ".join(f"w{i}" for i in range(20)), src, "en")
        assert len(out[0].split()) < len(out[1].split())
        assert len(out[0].split()) in range(3, 8)

    def test_snaps_to_punctuation(self):
        src = chunks("When did you get out of jail", "from Harris County")
        out = split_translation("متى خرجت من السجن، من مقاطعة هاريس؟", src, "ar")
        assert out == ["متى خرجت من السجن،", "من مقاطعة هاريس؟"]

    def test_avoids_function_word_end(self):
        src = chunks("I went to the store", "and bought some milk")
        out = split_translation("Je suis allé dans le magasin et j'ai acheté du lait", src, "fr")
        assert out[0].split()[-1] not in ("le", "dans", "du")

    def test_arabic_particles(self):
        src = chunks("he went to the house", "of his mother yesterday")
        out = split_translation("ذهب إلى البيت في الصباح الباكر مع أمه", src, "ar")
        assert out[0].split()[-1] not in ("إلى", "في", "مع")

    def test_joins_back_to_original(self):
        text = "Hola, ¿cómo estás? Muy bien, gracias por preguntar."
        out = split_translation(text, chunks("Hi, how are you?", "Very well,", "thanks for asking."), "es")
        assert " ".join(out) == text

    def test_chinese_character_based(self):
        src = chunks("I went to the shop,", "and bought milk and bread.")
        out = split_translation("我去了商店，买了牛奶和面包。", src, "zh")
        assert out == ["我去了商店，", "买了牛奶和面包。"]
        assert "".join(out) == "我去了商店，买了牛奶和面包。"

    def test_never_break_before_closing_punctuation(self):
        src = chunks("aaaa", "bbbb")
        for text in ("你好。我们走", "他说「好」了吗", "一二三四、五六七八"):
            out = split_translation(text, src, "zh")
            assert all(not p[0] in "。、」，" for p in out if p)

    def test_thai_keeps_combining_marks(self):
        out = split_translation("ไม่ได้ไปที่นั่น", chunks("a", "b"), "th")
        assert "".join(out) == "ไม่ได้ไปที่นั่น"
        for p in out:
            assert p and not ("ั" <= p[0] <= "ฺ" or "็" <= p[0] <= "๎")

    def test_fewer_words_than_chunks(self):
        out = split_translation("Oui merci", chunks("a", "b", "c"), "fr")
        assert len(out) == 3
        assert [p for p in out if p] == ["Oui", "merci"]

    def test_empty_text(self):
        assert split_translation("", chunks("a", "b"), "en") == ["", ""]

    def test_no_chunks(self):
        assert split_translation("text", [], "en") == []

    def test_durations_used_when_chunk_texts_empty(self):
        src = chunks("", "", durations=[1.0, 3.0])
        out = split_translation(" ".join(f"w{i}" for i in range(12)), src, "en")
        assert len(out[0].split()) < len(out[1].split())

    def test_bidi_marks_removed(self):
        out = split_translation("\u200fمرحبا بك في البيت", chunks("hello", "welcome home"), "ar")
        assert all("\u200f" not in p for p in out)


class TestSplitText:
    def test_equal_weights(self):
        out = split_text(" ".join(["word"] * 12), [1, 1, 1], "en")
        assert [len(p.split()) for p in out] == [4, 4, 4]

    def test_zero_weights_mean_equal(self):
        out = split_text("a b c d", [0, 0], "en")
        assert out == ["a b", "c d"]
