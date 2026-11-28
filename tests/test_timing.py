"""Tests for lisan.core.timing (build_cues and finalize)."""
from __future__ import annotations

import random

import pytest

from lisan.config import SegmentationConfig
from lisan.core.linebreak import visual_len
from lisan.core.segment import build_sentences, plan_all
from lisan.core.timing import build_cues, finalize, merge_short_cues
from lisan.models import Cue, Sentence, Word


def W(text: str, start: float = 1.0, dur: float = 0.3, gap: float = 0.05,
      pauses: dict | None = None) -> list[Word]:
    pauses = pauses or {}
    out, t = [], start
    for i, tok in enumerate(text.split()):
        out.append(Word(tok, round(t, 3), round(t + dur, 3)))
        t += dur + gap + pauses.get(i, 0.0)
    return out


def planned(text: str, cfg=None, lang="en", **kw) -> list[Sentence]:
    cfg = cfg or SegmentationConfig()
    ss = build_sentences(W(text, **kw), cfg, lang)
    plan_all(ss, cfg, lang)
    return ss


def assert_monotonic(cues, min_gap=0.0):
    for c in cues:
        assert c.end > c.start
    for a, b in zip(cues, cues[1:]):
        assert b.start >= a.end + min_gap - 1e-6


CFG = SegmentationConfig()


# =============================================================================== finalize
class TestFinalize:
    def test_lead_in_and_linger(self):
        out = finalize([Cue(10.0, 13.0, "A reasonably long line of text here.")], CFG, "en")
        assert out[0].start == pytest.approx(10.0 - CFG.lead_in)
        assert out[0].end == pytest.approx(13.0 + CFG.linger)

    def test_min_duration(self):
        out = finalize([Cue(5.0, 5.2, "Hi.")], CFG, "en")
        assert out[0].end - out[0].start == pytest.approx(CFG.min_cue_duration)

    def test_reading_speed(self):
        text = "x" * 51                                   # 51 chars at 17 cps -> 3 s
        out = finalize([Cue(0.0, 1.0, text)], SegmentationConfig(reading_speed_cps=17), "en")
        assert out[0].end - out[0].start == pytest.approx(3.0)

    def test_per_language_cps_when_zero(self):
        text = "ا" * 30                                   # Arabic default 15 cps -> 2 s
        out = finalize([Cue(1.0, 1.5, text)], SegmentationConfig(reading_speed_cps=0), "ar")
        assert out[0].end - out[0].start == pytest.approx(2.0)

    def test_never_into_next_cue(self):
        cues = [Cue(0.0, 0.5, "x" * 60), Cue(1.2, 3.0, "next one")]
        out = finalize(cues, CFG, "en")
        assert out[0].end <= out[1].start - CFG.min_gap + 1e-9

    def test_borrows_next_lead_in_when_too_short(self):
        cues = [Cue(0.0, 0.3, "Hi."), Cue(0.8, 2.0, "next one")]
        out = finalize(cues, CFG, "en")
        assert out[1].start == pytest.approx(0.8)              # lead-in given up
        assert out[0].end == pytest.approx(0.8 - CFG.min_gap)

    def test_closes_short_gaps(self):
        cues = [Cue(0.0, 2.0, "first line of speech"), Cue(2.7, 4.0, "second line")]
        out = finalize(cues, CFG, "en")
        gap = out[1].start - out[0].end
        assert gap == pytest.approx(CFG.min_gap)

    def test_long_gap_not_closed(self):
        cues = [Cue(0.0, 2.0, "first line of speech"), Cue(5.0, 6.0, "second line")]
        out = finalize(cues, CFG, "en")
        assert out[0].end == pytest.approx(2.0 + CFG.linger)

    def test_no_linger_through_long_silence(self):
        out = finalize([Cue(0.0, 2.0, "short"), Cue(30.0, 31.0, "later")], CFG, "en")
        assert out[0].end - out[0].start <= max(CFG.min_cue_duration, 2.0 + CFG.lead_in + CFG.linger) + 1e-9

    def test_max_duration_cap(self):
        out = finalize([Cue(0.0, 1.0, "x" * 300)], CFG, "en")
        assert out[0].end - out[0].start <= CFG.max_cue_duration + 1e-9

    def test_speech_longer_than_max_is_not_cut(self):
        out = finalize([Cue(0.0, 9.0, "long speech")], CFG, "en")
        assert out[0].end >= 9.0

    def test_sorted_and_overlaps_removed(self):
        cues = [Cue(5.0, 6.0, "b"), Cue(0.0, 7.0, "a"), Cue(5.0, 5.5, "c")]
        out = finalize(cues, CFG, "en")
        assert [c.text for c in out] == ["a", "c", "b"]          # by start, then end
        assert_monotonic(out, CFG.min_gap)

    def test_empty_texts_dropped(self):
        assert finalize([Cue(0, 1, "  "), Cue(1, 2, "")], CFG, "en") == []
        assert finalize([], CFG, "en") == []

    def test_lead_in_does_not_reach_into_previous_speech(self):
        out = finalize([Cue(0.0, 1.0, "aaa"), Cue(1.02, 2.0, "bbb")], CFG, "en")
        assert out[1].start >= 1.0

    def test_start_never_negative(self):
        assert finalize([Cue(0.01, 1.0, "hello")], CFG, "en")[0].start == 0.0

    def test_random_inputs_are_monotonic(self):
        rng = random.Random(7)
        for _ in range(50):
            cues, t = [], 0.0
            for _ in range(30):
                t += rng.uniform(-0.5, 2.0)
                d = rng.uniform(0.0, 5.0)
                cues.append(Cue(max(0, t), max(0, t) + d, "w" * rng.randint(1, 90)))
            out = finalize(cues, CFG, "en")
            assert len(out) == len(cues)
            assert_monotonic(out, CFG.min_gap)

    def test_input_not_mutated(self):
        cues = [Cue(1.0, 2.0, "text")]
        finalize(cues, CFG, "en")
        assert (cues[0].start, cues[0].end) == (1.0, 2.0)


# =============================================================================== build_cues
class TestBuildCues:
    def test_source_track(self):
        ss = planned("I took a taxi home. I went in the house and everything was fine.", pauses={4: 1.0})
        cues = build_cues(ss, None, CFG, "en")
        assert [c.text for c in cues] == ["I took a taxi home.",
                                          "I went in the house\nand everything was fine."]
        assert [c.sentence_id for c in cues] == [0, 1]
        assert_monotonic(cues, CFG.min_gap)

    def test_translation_inherits_chunk_times(self):
        ss = planned("How did you determine that she was missing?", pauses={0: 2.0})
        assert len(ss[0].chunks) == 2
        cues = build_cues(ss, {0: ["كيف", "حددت أنها مفقودة؟"]}, CFG, "ar")
        assert [c.text for c in cues] == ["كيف", "حددت أنها مفقودة؟"]
        assert cues[0].start == pytest.approx(ss[0].chunks[0].start - CFG.lead_in)
        assert cues[1].start == pytest.approx(ss[0].chunks[1].start - CFG.lead_in)
        assert "‏" not in cues[0].text                       # writers add RTL marks

    def test_string_keys_accepted(self):
        ss = planned("Hello there.")
        assert build_cues(ss, {"0": ["Bonjour."]}, CFG, "fr")[0].text == "Bonjour."

    def test_missing_translation_skipped(self):
        ss = planned("One. Two.", pauses={0: 1.0})
        cues = build_cues(ss, {1: ["Deux."]}, CFG, "fr")
        assert [c.text for c in cues] == ["Deux."]

    def test_empty_segment_merged_into_previous(self):
        ss = planned("How did you determine that she was missing?", pauses={0: 2.0})
        cues = build_cues(ss, {0: ["Comment as-tu su qu'elle avait disparu ?", ""]}, CFG, "fr")
        assert len(cues) == 1
        assert cues[0].end >= ss[0].chunks[1].end

    def test_empty_first_segment_merged_into_next(self):
        ss = planned("How did you determine that she was missing?", pauses={0: 2.0})
        cues = build_cues(ss, {0: ["", "Comment as-tu su qu'elle avait disparu ?"]}, CFG, "fr")
        assert len(cues) == 1
        assert cues[0].start == pytest.approx(ss[0].chunks[0].start - CFG.lead_in)

    def test_all_empty_skipped(self):
        ss = planned("Hello there.")
        assert build_cues(ss, {0: [""]}, CFG, "fr") == []

    def test_wrong_segment_count_resplit(self):
        ss = planned("How did you determine that she was missing?", pauses={0: 2.0})
        cues = build_cues(ss, {0: ["Comment as-tu su qu'elle avait disparu ?"]}, CFG, "fr")
        assert len(cues) == 2
        assert " ".join(c.text.replace("\n", " ") for c in cues) == "Comment as-tu su qu'elle avait disparu ?"

    def test_overlong_translation_split_in_time(self):
        ss = planned("I went to the store yesterday.")
        long_fr = ("Je suis allé au magasin hier après-midi avec ma sœur et nous avons acheté "
                   "beaucoup de choses, du pain, du lait, des fruits et des légumes pour la semaine.")
        cues = build_cues(ss, {0: [long_fr]}, CFG, "fr")
        assert len(cues) >= 2
        for c in cues:
            ls = c.text.split("\n")
            assert len(ls) <= 2 and all(visual_len(l) <= 42 for l in ls)
        assert " ".join(c.text.replace("\n", " ") for c in cues) == long_fr
        assert_monotonic(cues, CFG.min_gap)
        ch = ss[0].chunks[0]
        assert cues[0].start == pytest.approx(ch.start - CFG.lead_in)

    def test_lines_wrapped_per_language_default(self):
        ss = planned("I went to the store yesterday and bought some milk.")
        zh = "我昨天去了商店买了一些牛奶还有面包和水果然后就回家了"
        cues = build_cues(ss, {0: [zh]}, SegmentationConfig(max_chars_per_line=0), "zh")
        for c in cues:
            assert all(len(l) <= 18 for l in c.text.split("\n"))
            assert " " not in c.text

    def test_sentence_without_chunks(self):
        s = Sentence(id=3, start=1.0, end=2.0, text="Unplanned sentence.", words=[])
        cues = build_cues([s], None, CFG, "en")
        assert cues[0].text == "Unplanned sentence." and cues[0].sentence_id == 3

    def test_quick_exchange_merged_into_one_two_line_cue(self):
        ss = planned("Me and my mom, I love her. I do. I really love my mother.", gap=0.04)
        cues = build_cues(ss, None, CFG, "en")
        joined = [c.text for c in cues]
        assert "I do." not in joined
        assert any(t.split("\n") in (["I do.", "I really love my mother."],
                                     ["Me and my mom, I love her.", "I do."]) for t in joined)
        assert_monotonic(cues, CFG.min_gap)

    def test_partial_chunks_never_merged(self):
        # "How" is part of the next sentence: it must not be glued to "Mm-hmm."
        ss = planned("Mm-hmm. How did you determine that she was missing?", gap=0.04,
                     pauses={1: 2.0})
        cues = build_cues(ss, None, CFG, "en")
        assert "Mm-hmm.\nHow" not in [c.text for c in cues]

    def test_no_merge_when_pause_is_long(self):
        ss = planned("Yes. Then we left the house together.", pauses={0: 1.5})
        cues = build_cues(ss, None, CFG, "en")
        assert cues[0].text == "Yes."


class TestMergeShortCues:
    def test_merge_requires_single_lines(self):
        cues = [Cue(0.0, 0.3, "Hi.", 0), Cue(0.35, 3.0, "a much longer second sentence\nwith two lines", 1)]
        assert len(merge_short_cues(cues, CFG, "en", 42, 2)) == 2

    def test_merge_respects_max_lines(self):
        cues = [Cue(0.0, 0.3, "Hi.", 0), Cue(0.35, 1.0, "Hello.", 1)]
        assert len(merge_short_cues(cues, CFG, "en", 42, 1)) == 2
        merged = merge_short_cues(cues, CFG, "en", 42, 2)
        assert len(merged) == 1 and merged[0].text == "Hi.\nHello."
        assert (merged[0].start, merged[0].end) == (0.0, 1.0)
