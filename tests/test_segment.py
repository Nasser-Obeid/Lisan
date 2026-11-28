"""Tests for lisan.core.segment: word sanitising, sentences, chunk planning, edit re-timing."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from lisan.config import SegmentationConfig
from lisan.core import punctuate, segment, timing, writers
from lisan.core.segment import (build_sentences, core_of, ends_sentence, join_words,
                                plan_all, plan_chunks, retime_edited_sentence, sanitize_words)
from lisan.models import Sentence, Word

REF_EN = Path("/home/claude/reference/Timeline 1.en.srt")


def W(text: str, start: float = 0.0, dur: float = 0.3, gap: float = 0.05,
      pauses: dict | None = None) -> list[Word]:
    pauses = pauses or {}
    out, t = [], start
    for i, tok in enumerate(text.split()):
        out.append(Word(tok, round(t, 3), round(t + dur, 3)))
        t += dur + gap + pauses.get(i, 0.0)
    return out


def sentence_of(words: list[Word], sid: int = 0) -> Sentence:
    return Sentence(id=sid, start=words[0].start, end=words[-1].end,
                    text=join_words(w.text for w in words), words=words)


def chunk_texts(s: Sentence, cfg=None, lang="en") -> list[str]:
    return [c.text for c in plan_chunks(s, cfg or SegmentationConfig(), lang)]


# =============================================================================== text helpers
class TestJoinWords:
    def test_spaces_between_words(self):
        assert join_words(["Hello,", "world."]) == "Hello, world."

    def test_no_space_before_punctuation_and_contractions(self):
        assert join_words(["Hello", ",", "it", "'s", "fine", "!"]) == "Hello, it's fine!"
        assert join_words(["(", "aside", ")"]) == "(aside)"
        assert join_words(["¿", "Qué", "?"], "es") == "¿Qué?"

    def test_no_space_scripts(self):
        assert join_words(list("我们走吧") + ["。"], "zh") == "我们走吧。"
        assert join_words(["今日は", "いい", "天気", "です", "ね。"], "ja") == "今日はいい天気ですね。"

    def test_latin_words_inside_cjk_keep_a_space(self):
        assert join_words(["我", "用", "iPhone", "15", "拍", "的"], "zh") == "我用iPhone 15拍的"

    def test_empty_tokens_ignored(self):
        assert join_words(["a", "", "  ", "b"]) == "a b"


class TestEndsSentence:
    @pytest.mark.parametrize("word,nxt,pause,expected", [
        ("home.", "I", 0.0, True),
        ("Dr.", "Smith", 0.0, False),
        ("Mr.", "Jones", 0.5, False),
        ("e.g.", "dogs", 0.0, False),
        ("a.m.", "I", 0.0, False),        # "at 2:30 a.m. I took a taxi" - "I" is always capitalised
        ("a.m.", "I", 0.8, True),         # ... unless there is a clear pause
        ("p.m.", "Then", 0.1, True),
        ("U.S.", None, 0.0, True),
        ("U.S.", "army", 0.0, False),
        ("3.", "5", 0.0, False),          # decimal split by the tokenizer
        ("J.", "K.", 0.0, False),         # initials
        ("No.", "5", 0.0, False),
        ("No.", "I", 0.0, True),          # the word "No."
        ("again...", "going", 0.1, False),  # trail-off inside a sentence
        ("again…", "Anyway,", 0.1, True),
        ("what?!", "No", 0.0, True),
        ('stop."', "Then", 0.0, True),    # closing quote after the full stop
        ("right?)", "So", 0.0, True),
        ("2:30", "and", 0.0, False),
        ("well,", "so", 0.0, False),
        ("好。", "我", 0.0, True),
        ("صحيح؟", "نعم", 0.0, True),
    ])
    def test_cases(self, word, nxt, pause, expected):
        assert ends_sentence(word, nxt, pause, "en") is expected

    def test_german_ordinal(self):
        assert ends_sentence("5.", "Mai", 0.0, "de") is False
        assert ends_sentence("5.", "Mai", 0.0, "en") is True

    def test_ellipsis_at_end(self):
        assert ends_sentence("so...", None) is True


# =============================================================================== sanitize
class TestSanitize:
    def test_drops_empty_and_strips(self):
        out = sanitize_words([Word(" hi ", 0, 0.3), Word("  ", 0.3, 0.4), Word("\u200fyou", 0.4, 0.7)])
        assert [w.text for w in out] == ["hi", "you"]

    def test_glues_punctuation_tokens(self):
        out = sanitize_words([Word("Hello", 0, 0.4), Word(",", 0.4, 0.45), Word("world", 0.5, 0.9),
                              Word("?", 0.9, 0.95)])
        assert [w.text for w in out] == ["Hello,", "world?"]

    def test_glues_opening_punctuation_to_next_word(self):
        out = sanitize_words([Word("¿", 0, 0.1), Word("Qué", 0.1, 0.4), Word("?", 0.4, 0.45)])
        assert [w.text for w in out] == ["¿Qué?"]

    def test_glues_contraction_suffix(self):
        out = sanitize_words([Word("it", 0, 0.2), Word("'s", 0.2, 0.3), Word("fine", 0.35, 0.7)])
        assert [w.text for w in out] == ["it's", "fine"]
        assert out[0].end == pytest.approx(0.3)

    def test_overlaps_removed_and_monotonic(self):
        out = sanitize_words([Word("a", 0.0, 0.5), Word("b", 0.3, 0.8), Word("c", 0.2, 1.0)])
        for prev, cur in zip(out, out[1:]):
            assert cur.start >= prev.end - 1e-9
            assert cur.start >= prev.start
        assert all(w.end >= w.start for w in out)

    def test_zero_duration_gets_positive_duration(self):
        out = sanitize_words([Word("one", 0.0, 0.4), Word("two", 0.5, 0.5), Word("three", 1.0, 1.4)])
        assert out[1].end > out[1].start
        assert out[1].end <= out[2].start

    def test_negative_duration_fixed(self):
        out = sanitize_words([Word("one", 1.0, 0.5), Word("two", 1.2, 1.6)])
        assert out[0].end >= out[0].start

    def test_long_word_after_silence_start_trimmed(self):
        # "So" claims 3 s, but the silence before it was absorbed: the start moves later.
        ws = [Word("Okay.", 0.0, 0.4), Word("So", 2.0, 5.0), Word("then", 5.0, 5.3)]
        out = sanitize_words(ws)
        assert out[1].end == pytest.approx(5.0)
        assert out[1].start > 4.0

    def test_long_word_before_silence_end_trimmed(self):
        ws = [Word("I", 0.0, 0.2), Word("know", 0.2, 4.0), Word("Yes", 8.0, 8.3)]
        out = sanitize_words(ws)
        assert out[1].start == pytest.approx(0.2)
        assert out[1].end < 1.2

    def test_nan_times_repaired(self):
        out = sanitize_words([Word("a", 0.0, 0.3), Word("b", float("nan"), float("nan")),
                              Word("c", 1.0, 1.3)])
        assert all(not math.isnan(w.start) and not math.isnan(w.end) for w in out)
        assert out[1].start >= out[0].end

    def test_input_not_mutated(self):
        ws = [Word("a", 0.0, 0.5), Word("b", 0.3, 0.8)]
        sanitize_words(ws)
        assert ws[0].end == 0.5 and ws[1].start == 0.3

    def test_empty(self):
        assert sanitize_words([]) == []


# =============================================================================== sentences
class TestBuildSentences:
    def test_split_on_punctuation(self):
        ss = build_sentences(W("I took a taxi home. I went in the house."), SegmentationConfig(), "en")
        assert [s.text for s in ss] == ["I took a taxi home.", "I went in the house."]
        assert [s.id for s in ss] == [0, 1]
        assert ss[0].start == ss[0].words[0].start and ss[0].end == ss[0].words[-1].end

    def test_abbreviations_do_not_split(self):
        ss = build_sentences(W("Dr. Smith arrived at 2:30 a.m. I saw him. He left at 5 p.m. Then we ate."),
                             SegmentationConfig(), "en")
        assert [s.text for s in ss] == ["Dr. Smith arrived at 2:30 a.m. I saw him.",
                                        "He left at 5 p.m.", "Then we ate."]

    def test_question_exclamation_and_quotes(self):
        ss = build_sentences(W('Really?! He said "stop." Then he left.'), SegmentationConfig(), "en")
        assert [s.text for s in ss] == ["Really?!", 'He said "stop."', "Then he left."]

    def test_long_silence_splits(self):
        cfg = SegmentationConfig(sentence_pause=3.0)
        ss = build_sentences(W("we were there and then nothing happened", pauses={3: 3.5}), cfg, "en")
        assert [s.text for s in ss] == ["we were there and", "then nothing happened"]

    def test_short_fragment_before_long_silence_is_kept(self):
        # "I [3 s] want my mom to be okay." -> one sentence (a lone "I" cannot be translated).
        ss = build_sentences(W("I want my mom to be okay.", pauses={0: 3.2}), SegmentationConfig(), "en")
        assert len(ss) == 1
        assert ss[0].text == "I want my mom to be okay."

    def test_very_long_silence_always_splits(self):
        ss = build_sentences(W("I want my mom to be okay.", pauses={0: 7.0}), SegmentationConfig(), "en")
        assert len(ss) == 2

    def test_cap_picks_a_good_boundary(self):
        # 30 unpunctuated words, cap 20: the cut should land at the clear pause, not at word 20.
        text = " ".join(f"w{i}" for i in range(30))
        ws = W(text, pauses={14: 0.8})
        cfg = SegmentationConfig(max_sentence_words=20, sentence_pause=3.0)
        ss = build_sentences(ws, cfg, "en")
        assert len(ss[0].words) == 15
        assert sum(len(s.words) for s in ss) == 30
        assert all(len(s.words) <= 20 for s in ss)

    def test_cap_prefers_conjunction(self):
        words = ("we went to the shop and bought some bread the milk was gone so we drove to "
                 "another place and it was closed").split()
        ws = W(" ".join(words))
        ss = build_sentences(ws, SegmentationConfig(max_sentence_words=16), "en")
        first_last = core_of(ss[0].words[-1].text)
        assert first_last not in ("the", "to", "a")
        assert core_of(ss[1].words[0].text) in ("so", "and", "the")

    def test_no_space_language_text(self):
        ws = [Word(ch, i * 0.2, i * 0.2 + 0.18) for i, ch in enumerate("我们走吧。好的。")]
        ss = build_sentences(sanitize_words(ws), SegmentationConfig(), "zh")
        assert [s.text for s in ss] == ["我们走吧。", "好的。"]

    def test_all_words_kept_in_order(self):
        ws = W("one two. three four? five six")
        ss = build_sentences(ws, SegmentationConfig(), "en")
        assert [w for s in ss for w in s.words] == ws

    def test_empty(self):
        assert build_sentences([], SegmentationConfig(), "en") == []


# =============================================================================== chunks
class TestPlanChunks:
    def test_short_sentence_stays_whole(self):
        s = sentence_of(W("Because I'm nosy, and I mean, the car is there."))
        assert chunk_texts(s) == ["Because I'm nosy, and I mean, the car is there."]

    def test_hard_limits_never_exceeded(self):
        cfg = SegmentationConfig()
        text = ("so what we're trying to do here is just to get a timeline of everything that "
                "happened on that day because the family wants to know where she went and who she "
                "was with before she disappeared from the house")
        s = sentence_of(W(text, dur=0.25, gap=0.03))
        chunks = plan_chunks(s, cfg, "en")
        assert len(chunks) >= 3
        for c in chunks:
            assert len(c.text) <= cfg.max_lines * cfg.max_chars_per_line
            assert c.end - c.start <= cfg.max_cue_duration + 1e-9

    def test_chunks_cover_all_words_contiguously(self):
        s = sentence_of(W(" ".join(f"word{i}" for i in range(50))))
        chunks = plan_chunks(s, SegmentationConfig(), "en")
        assert chunks[0].word_start == 0 and chunks[-1].word_end == 50
        for a, b in zip(chunks, chunks[1:]):
            assert a.word_end == b.word_start
        for c in chunks:
            assert c.start == s.words[c.word_start].start
            assert c.end == s.words[c.word_end - 1].end
            assert c.text == join_words(w.text for w in s.words[c.word_start:c.word_end])

    def test_long_pause_forces_split(self):
        s = sentence_of(W("How did you determine that she was missing?", pauses={0: 2.0}))
        assert chunk_texts(s) == ["How", "did you determine that she was missing?"]

    def test_duration_limit(self):
        # Slow speech: 12 words over ~12 s, well under the char limit but over 7 s.
        s = sentence_of(W("and then we waited there for a very long time in the cold", dur=0.9, gap=0.1))
        chunks = plan_chunks(s, SegmentationConfig(), "en")
        assert len(chunks) >= 2
        assert all(c.end - c.start <= 7.0 for c in chunks)

    def test_prefers_comma(self):
        s = sentence_of(W("I looked through her bag very carefully in the kitchen, and her wallet "
                          "was there with all of her identification and her pills"))
        first = chunk_texts(s)[0]
        assert first.endswith("kitchen,")

    def test_prefers_pause(self):
        text = ("we drove for hours along the coast road looking for any sign of the car "
                "and nobody had seen anything at all that night")
        ws = W(text, dur=0.2, gap=0.02, pauses={14: 0.6})        # pause after "car"
        first = chunk_texts(sentence_of(ws))[0]
        assert first.endswith("car")

    def test_prefers_conjunction_in_run_on_speech(self):
        # The user's run-on stretch with no punctuation and no pauses at all.
        text = ("trying to do is just trying to get a timeline okay so I want to start back with "
                "what time when did you uh move in with your mom again oh wow um how long goes that when")
        ws = W(text, dur=0.2, gap=0.02)
        texts = chunk_texts(sentence_of(ws))
        assert texts == ["trying to do is just trying to get a timeline",
                         "okay so I want to start back with what time",
                         "when did you uh move in with your mom again",
                         "oh wow um how long goes that when"]

    def test_never_ends_on_function_word_when_avoidable(self):
        text = ("she told me that the people who live next door to my mother have been watching "
                "the house for a long time and they saw a car in the driveway at night")
        for c in chunk_texts(sentence_of(W(text, dur=0.22, gap=0.02))):
            assert core_of(c.split()[-1]) not in {"the", "a", "to", "of", "my", "that", "and"}

    def test_number_and_unit_kept_together(self):
        text = "we waited there for almost 45 minutes in the rain before anyone came out to help us at all"
        for c in chunk_texts(sentence_of(W(text, dur=0.3, gap=0.03))):
            assert not c.endswith(" 45")

    def test_single_overlong_word_allowed(self):
        cfg = SegmentationConfig(max_chars_per_line=10, max_lines=1)
        s = sentence_of(W("supercalifragilisticexpialidocious yes"))
        texts = chunk_texts(s, cfg)
        assert "supercalifragilisticexpialidocious" in texts[0]

    def test_whole_short_sentence_not_penalised(self):
        s = sentence_of(W("Okay."))
        assert chunk_texts(s) == ["Okay."]

    def test_empty_sentence(self):
        s = Sentence(id=0, start=1.0, end=2.0, text="(music)", words=[])
        chunks = plan_chunks(s, SegmentationConfig(), "en")
        assert len(chunks) == 1 and chunks[0].text == "(music)"

    def test_no_space_language_limits(self):
        cfg = SegmentationConfig()      # 42 Latin chars -> 18 per line for Chinese
        text = "我们今天要去市场买一些新鲜的水果和蔬菜然后回家做一顿丰盛的晚餐给全家人吃好不好呢我觉得很好"
        ws = [Word(ch, i * 0.15, i * 0.15 + 0.14) for i, ch in enumerate(text)]
        chunks = plan_chunks(sentence_of(ws), cfg, "zh")
        assert len(chunks) >= 2
        assert "".join(c.text for c in chunks) == text
        assert all(len(c.text) <= 36 for c in chunks)
        assert all(" " not in c.text for c in chunks)

    def test_spanish_lexicon(self):
        text = ("fuimos al mercado de la ciudad para comprar fruta fresca pero no había nada "
                "porque todos los puestos estaban cerrados")
        texts = chunk_texts(sentence_of(W(text, dur=0.25, gap=0.02)), lang="es")
        for c in texts[:-1]:
            assert core_of(c.split()[-1]) not in {"de", "la", "el", "para", "al"}

    def test_plan_all_fills_every_sentence(self):
        ss = build_sentences(W("One. Two three. Four five six."), SegmentationConfig(), "en")
        plan_all(ss, SegmentationConfig(), "en")
        assert all(s.chunks for s in ss)

    def test_unknown_language_uses_punctuation_and_pauses_only(self):
        text = "a b c d e f g h, i j k l m n o p q r s t u v w x y z aa bb cc dd ee ff gg"
        texts = chunk_texts(sentence_of(W(text, dur=0.3, gap=0.05)),
                            SegmentationConfig(max_chars_per_line=20), "xx")
        assert texts[0].endswith("h,")


class TestEffectiveLimits:
    def test_line_chars(self):
        assert segment.effective_line_chars(SegmentationConfig(max_chars_per_line=0), "ar") == 40
        assert segment.effective_line_chars(SegmentationConfig(max_chars_per_line=42), "en") == 42
        assert segment.effective_line_chars(SegmentationConfig(max_chars_per_line=42), "zh") == 18
        assert segment.effective_line_chars(SegmentationConfig(max_chars_per_line=0), "ja") == 20

    def test_cps(self):
        assert segment.effective_cps(SegmentationConfig(reading_speed_cps=0), "ar") == 15
        assert segment.effective_cps(SegmentationConfig(reading_speed_cps=20), "ar") == 20


# =============================================================================== edit re-timing
class TestRetime:
    def test_unchanged_words_keep_timings(self):
        orig = W("when did you get out of jail")
        new = retime_edited_sentence(orig, "When did you get out of jail?", orig[0].start, orig[-1].end)
        assert [w.text for w in new] == ["When", "did", "you", "get", "out", "of", "jail?"]
        for a, b in zip(orig, new):
            assert (a.start, a.end) == (b.start, b.end)

    def test_one_for_one_correction_keeps_timing(self):
        orig = W("from harris county")
        new = retime_edited_sentence(orig, "from Harrison County", 0, 2)
        assert [(w.start, w.end) for w in new] == [(w.start, w.end) for w in orig]

    def test_inserted_words_interpolated_in_gap(self):
        orig = W("I went home", pauses={1: 1.0})
        new = retime_edited_sentence(orig, "I went straight back home", orig[0].start, orig[-1].end)
        assert [w.text for w in new] == ["I", "went", "straight", "back", "home"]
        assert new[2].start >= orig[1].end - 1e-9 and new[3].end <= orig[2].start + 1e-9
        assert (new[4].start, new[4].end) == (orig[2].start, orig[2].end)

    def test_replaced_span_uses_original_span(self):
        orig = W("how long goes that")
        new = retime_edited_sentence(orig, "how long has it been since", 0, 5)
        assert new[0].start == orig[0].start
        assert new[2].start >= orig[1].end - 1e-9
        assert new[-1].end == pytest.approx(orig[-1].end)

    def test_monotonic_and_clamped(self):
        orig = W("a b c d")
        new = retime_edited_sentence(orig, "x a y b z c w d v", 0.2, 1.2)
        assert all(0.2 - 1e-9 <= w.start <= w.end <= 1.2 + 1e-9 for w in new)
        assert all(b.start >= a.end - 1e-9 for a, b in zip(new, new[1:]))

    def test_no_original_words(self):
        new = retime_edited_sentence([], "brand new text", 1.0, 2.5)
        assert [w.text for w in new] == ["brand", "new", "text"]
        assert new[0].start == 1.0 and new[-1].end == 2.5

    def test_cjk_text_tokenised_by_character(self):
        orig = [Word(ch, i * 0.3, i * 0.3 + 0.25) for i, ch in enumerate("我们走")]
        new = retime_edited_sentence(orig, "我们走吧。", 0.0, 1.5)
        assert [w.text for w in new][:3] == ["我", "们", "走"]
        assert new[-1].text == "吧。"
        assert (new[0].start, new[0].end) == (orig[0].start, orig[0].end)

    def test_empty_new_text(self):
        assert retime_edited_sentence(W("a b"), "   ", 0, 1) == []


# =============================================================================== regression
def _ref_cues():
    if not REF_EN.exists():
        pytest.skip("reference SRT not available")
    return writers.read_srt(REF_EN)


def _synth(cues):
    words = []
    for c in cues:
        toks = c.text.split()
        total = sum(len(t) + 1 for t in toks)
        t = c.start
        for tok in toks:
            d = (c.end - c.start) * (len(tok) + 1) / total
            words.append(Word(tok, t, t + d))
            t += d
    return words


@pytest.fixture(scope="module")
def reference_pipeline():
    cfg = SegmentationConfig()
    cues_in = _ref_cues()
    words = segment.sanitize_words(_synth(cues_in))
    words = punctuate.heuristic_restore(words, "en")
    sentences = segment.build_sentences(words, cfg, "en")
    segment.plan_all(sentences, cfg, "en")
    cues = timing.build_cues(sentences, None, cfg, "en")
    return cfg, cues_in, words, sentences, cues


class TestReferenceRegression:
    """Built from the user's real file that showed the 'cut mid-sentence' problem."""

    def test_every_word_survives(self, reference_pipeline):
        _cfg, cues_in, words, sentences, _ = reference_pipeline
        n_in = sum(len(c.text.split()) for c in cues_in)
        assert len(words) == n_in
        assert sum(len(s.words) for s in sentences) == n_in
        assert sum(c.word_end - c.word_start for s in sentences for c in s.chunks) == n_in

    def test_hard_limits(self, reference_pipeline):
        cfg, _, _, sentences, _ = reference_pipeline
        for s in sentences:
            assert len(s.words) <= cfg.max_sentence_words
            for c in s.chunks:
                assert len(c.text) <= cfg.max_lines * cfg.max_chars_per_line, c.text
                assert c.end - c.start <= cfg.max_cue_duration + 1e-6, c.text

    def test_no_chunk_ends_on_bad_function_word(self, reference_pipeline):
        cfg, _, _, sentences, _ = reference_pipeline
        bad = {"the", "a", "to", "of", "my"}
        for s in sentences:
            for i, c in enumerate(s.chunks):
                last = c.text.split()[-1]
                if core_of(last) in bad and i + 1 < len(s.chunks):
                    # Allowed only when the speaker paused there (a forced split).
                    nxt = s.words[c.word_end]
                    assert nxt.start - s.words[c.word_end - 1].end >= cfg.chunk_pause, c.text

    def test_punctuated_part_split_at_sentence_boundaries(self, reference_pipeline):
        _cfg, _, _, sentences, _ = reference_pipeline
        texts = [s.text for s in sentences]
        assert any(t.endswith("I took a taxi home.") for t in texts)
        assert "I went in the house and everything was fine." in texts
        assert "I figured, you know, I just went to my room." in texts
        # The taxi sentence is cut where the speaker paused, never across a sentence end.
        taxi = next(s for s in sentences if s.text.endswith("I took a taxi home."))
        assert taxi.chunks[-1].text == "took a taxi home."
        fine = next(s for s in sentences if s.text.startswith("I went in the house"))
        assert len(fine.chunks) == 1

    def test_run_on_stretch_cut_at_natural_boundaries(self, reference_pipeline):
        _cfg, _, _, sentences, _ = reference_pipeline
        chunks = [c.text for c in sentences[0].chunks]
        assert "when did you uh move in with your mom again" in chunks
        assert not any(c.endswith(" again oh") for c in chunks)      # the old script's cue

    def test_cues_monotonic_without_overlaps(self, reference_pipeline):
        cfg, _, _, _, cues = reference_pipeline
        for a, b in zip(cues, cues[1:]):
            assert a.start < a.end
            assert b.start >= a.end + cfg.min_gap - 1e-6
        assert cues[-1].start < cues[-1].end

    def test_short_cues_only_when_forced(self, reference_pipeline):
        cfg, _, _, _, cues = reference_pipeline
        for i, c in enumerate(cues):
            if c.end - c.start < cfg.min_cue_duration - 1e-6:
                assert i + 1 < len(cues), c.text
                assert cues[i + 1].start - c.end <= cfg.min_gap + 1e-3, c.text

    def test_lines_fit(self, reference_pipeline):
        cfg, _, _, _, cues = reference_pipeline
        for c in cues:
            lines = c.text.split("\n")
            assert len(lines) <= cfg.max_lines
            assert all(len(l) <= cfg.max_chars_per_line for l in lines), c.text

    def test_fewer_fragments_than_old_script(self, reference_pipeline):
        cfg, cues_in, _, _, cues = reference_pipeline
        old_one_word = sum(1 for c in cues_in if len(c.text.split()) == 1)
        new_one_word = sum(1 for c in cues if len(c.text.split()) == 1)
        assert new_one_word < old_one_word / 1.5
        old_short = sum(1 for c in cues_in if c.end - c.start < cfg.min_cue_duration)
        new_short = sum(1 for c in cues if c.end - c.start < cfg.min_cue_duration)
        assert new_short < old_short / 2


def test_import_transcript_json_applies_text_edits(tmp_path):
    """CLI --from-transcript with an edited .lisan/transcript.json (docs/CLI.md example 3)."""
    from lisan.core import pipeline
    from lisan.models import Transcript
    w = [Word("Hello", 0.0, 0.4), Word("there.", 0.5, 0.9)]
    zh = [Word("你", 2.0, 2.2), Word("好", 2.2, 2.4), Word("。", 2.4, 2.4)]
    t = Transcript(language="en", duration=5.0, sentences=[
        Sentence(0, 0.0, 0.9, "Hello there.", words=list(w)),
        Sentence(1, 2.0, 2.4, "你好。", words=list(zh)),          # no-space text: not an edit
        Sentence(2, 3.0, 3.5, "", words=[Word("um", 3.0, 3.5)]),  # emptied by the user: dropped
    ])
    p = tmp_path / "transcript.json"
    t.save(p)
    d = __import__("json").loads(p.read_text(encoding="utf-8"))
    d["sentences"][0]["text"] = "Hello Lisan."
    p.write_text(__import__("json").dumps(d, ensure_ascii=False), encoding="utf-8")
    out = pipeline.import_transcript_json(p)
    assert [s.id for s in out.sentences] == [0, 1]
    s0, s1 = out.sentences
    assert s0.edited and [x.text for x in s0.words] == ["Hello", "Lisan."]
    assert s0.words[0].start == 0.0 and s0.words[-1].end <= 0.9 + 1e-6
    assert not s1.edited and [x.text for x in s1.words] == ["你", "好", "。"]
