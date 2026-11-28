"""Tests for lisan.core.linebreak."""
from __future__ import annotations

import pytest

from lisan.core.linebreak import visual_len, wrap
from lisan.core.segment import core_of


def lines(text, max_chars=42, max_lines=2, lang="en"):
    return wrap(text, max_chars, max_lines, lang).split("\n")


class TestVisualLen:
    def test_ignores_marks_and_breaks(self):
        assert visual_len("\u200fمرحبا\n\u200fبك") == 7
        assert visual_len("a\u200eb") == 2
        assert visual_len("") == 0

    def test_combining_marks_take_no_width(self):
        assert visual_len("ไม่") == 2          # Thai tone/vowel mark above
        assert visual_len("مَرْحَبًا") == 5     # Arabic with tashkeel: 5 letters

    def test_cjk_counts_characters(self):
        assert visual_len("你好，世界") == 5


class TestWrap:
    def test_fits_on_one_line(self):
        assert wrap("I took a taxi home.", 42, 2, "en") == "I took a taxi home."

    def test_balanced_two_lines(self):
        ls = lines("I went in the house and everything was fine, then I went to my room.")
        assert len(ls) == 2
        assert all(len(l) <= 42 for l in ls)
        assert abs(len(ls[0]) - len(ls[1])) <= 20

    def test_prefers_break_after_punctuation(self):
        ls = lines("Because I'm nosy, and I mean, the car is there and it never moved.")
        assert ls[0].endswith(",")

    def test_no_line_ends_on_function_word(self):
        for text in ("I looked through her bag and I found the wallet of my mother in the kitchen",
                     "She has this little blue bag, and I looked through it very carefully"):
            for l in lines(text)[:-1]:
                assert core_of(l.split()[-1]) not in {"the", "a", "of", "my", "and", "to", "in"}

    def test_arabic_particles(self):
        text = "ذهبت إلى البيت في الصباح ووجدت أن كل شيء كان على ما يرام تماما"
        ls = lines(text, 40, 2, "ar")
        assert len(ls) == 2
        assert ls[0].split()[-1] not in {"إلى", "في", "على", "أن", "ما", "من"}

    def test_french_and_spanish(self):
        fr = lines("Je suis allé dans le magasin pour acheter du pain et du lait frais ce matin", lang="fr")
        assert fr[0].split()[-1] not in {"le", "dans", "du", "pour"}
        es = lines("Fuimos al mercado de la ciudad para comprar fruta y verduras frescas hoy", lang="es")
        assert es[0].split()[-1] not in {"de", "la", "al", "para"}

    def test_never_single_word_line_when_avoidable(self):
        ls = lines("Okay, so when did you discover that your mom was missing?")
        assert len(ls) == 2 and all(len(l.split()) >= 2 for l in ls)

    def test_max_lines_one(self):
        text = "a fairly long sentence that would normally be wrapped onto two lines here"
        assert wrap(text, 42, 1, "en") == text

    def test_three_lines_when_allowed_and_needed(self):
        text = " ".join(["word"] * 24)      # 119 chars
        ls = lines(text, 42, 3)
        assert len(ls) == 3 and all(len(l) <= 42 for l in ls)

    def test_uses_two_lines_before_three(self):
        ls = lines("I went in the house and everything was fine, then I went to my room.", 42, 3)
        assert len(ls) == 2

    def test_too_long_is_not_truncated(self):
        text = " ".join(["longword"] * 20)
        out = wrap(text, 42, 2, "en")
        assert out.replace("\n", " ") == text
        assert len(out.split("\n")) == 2

    def test_existing_line_breaks_rewrapped(self):
        assert wrap("I took a\ntaxi home.", 42, 2, "en") == "I took a taxi home."

    def test_rtl_marks_removed_before_wrapping(self):
        out = wrap("\u200fمرحبا بك", 40, 2, "ar")
        assert "\u200f" not in out

    def test_chinese_character_based(self):
        text = "这是一个很长的中文句子我们需要把它分成两行来显示好吗"
        ls = lines(text, 18, 2, "zh")
        assert len(ls) == 2 and "".join(ls) == text
        assert all(len(l) <= 18 for l in ls)

    def test_chinese_prefers_punctuation(self):
        ls = lines("这是一个很长的中文句子，我们需要把它分成两行来显示。", 18, 2, "zh")
        assert ls[0].endswith("，")

    @pytest.mark.parametrize("text", [
        "我们今天去了市场，买了很多东西。然后回家做饭",
        "他说：「我们走吧。」然后大家都离开了房间去吃饭",
        "今日はとても良い天気ですね、散歩に行きましょうか。",
    ])
    def test_never_break_before_closing_punctuation(self, text):
        for l in lines(text, 12, 2, "zh" if "们" in text or "他" in text else "ja")[1:]:
            assert l[0] not in "。、，」』）！？：；ー"

    def test_japanese_small_kana_not_line_initial(self):
        text = "ちょっと待ってくださいねきょうはとてもいそがしいです"
        for l in lines(text, 13, 2, "ja")[1:]:
            assert l[0] not in "ゃゅょっャュョッー"

    def test_latin_word_inside_cjk_not_broken(self):
        text = "我昨天买了一部新的iPhone手机然后回家给妈妈看了看"
        ls = lines(text, 13, 2, "zh")
        assert "iPhone" in ls[0] or "iPhone" in ls[1]

    def test_thai_breaks_at_spaces(self):
        text = "ฉันไปตลาดเมื่อวานนี้ แล้วก็ซื้อผลไม้มาเยอะมาก เพราะว่าราคาถูก"
        ls = lines(text, 35, 2, "th")
        assert len(ls) == 2
        assert ls[0] + " " + ls[1] == text

    def test_number_and_unit_kept(self):
        ls = lines("We waited outside the old police station for about 45 minutes before anyone came")
        assert not ls[0].endswith("45")
