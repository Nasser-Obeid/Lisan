"""Tests for lisan.core.punctuate (the model is faked: punctuators is not installed here)."""
from __future__ import annotations

import builtins
import sys
import types

import pytest

from lisan.config import TranscriptionConfig
from lisan.core import punctuate
from lisan.core.punctuate import apply_restored_text, heuristic_restore, needs_restoration, restore
from lisan.models import Word
from lisan.progress import Reporter


def W(text: str, dur: float = 0.3, gap: float = 0.05, pauses: dict | None = None) -> list[Word]:
    pauses = pauses or {}
    out, t = [], 0.0
    for i, tok in enumerate(text.split()):
        out.append(Word(tok, round(t, 3), round(t + dur, 3)))
        t += dur + gap + pauses.get(i, 0.0)
    return out


def texts(ws):
    return [w.text for w in ws]


def timings(ws):
    return [(w.start, w.end) for w in ws]


class LogReporter(Reporter):
    def __init__(self):
        self.logs = []

    def log(self, message, level="info"):
        self.logs.append((level, message))


RUN_ON = ("what time when did you uh move in with your mom again oh wow um how long goes that "
          "when did you realize that your mom was missing i got out of jail on the fifth")


# =============================================================================== detection
class TestNeedsRestoration:
    def test_long_unpunctuated_run(self):
        assert needs_restoration(W(RUN_ON))

    def test_punctuated_text(self):
        assert not needs_restoration(W("I took a taxi home. I went in the house and everything was fine. " * 3))

    def test_threshold(self):
        ws = W(" ".join(["word"] * 24) + ".")
        assert not needs_restoration(ws)
        assert needs_restoration(ws, min_run=10)

    def test_runs(self):
        ws = W(" ".join(["a"] * 30) + ". " + " ".join(["b"] * 5) + ".")
        # Words 0..28 have no sentence end; word 29 ("a.") ends that sentence.
        assert punctuate.unpunctuated_runs(ws) == [(0, 29)]


# =============================================================================== alignment
class TestApplyRestoredText:
    def test_copies_punctuation_and_casing(self):
        ws = W("what time when did you uh move in with your mom again oh wow")
        out = apply_restored_text(ws, "What time? When did you, uh, move in with your mom again? Oh, wow.".split())
        assert " ".join(texts(out)) == "What time? When did you, uh, move in with your mom again? Oh, wow."

    def test_timings_never_change(self):
        ws = W("i got out of jail on the fifth")
        out = apply_restored_text(ws, "I got out of jail on the fifth.".split())
        assert timings(out) == timings(ws)
        assert ws[0].text == "i"                       # input untouched

    def test_unmatched_words_kept(self):
        ws = W("we went to harris county jail")
        out = apply_restored_text(ws, "We went to Harrison County, jail.".split())
        assert texts(out) == ["We", "went", "to", "Harris", "County,", "jail."]

    def test_dropped_and_inserted_tokens(self):
        ws = W("so um i think that that is right")
        out = apply_restored_text(ws, "So, I think that is right.".split())
        assert out[0].text == "So,"
        assert out[1].text == "um"                     # dropped by the model: kept as is
        assert out[-1].text == "right."
        assert len(out) == len(ws)

    def test_strips_old_punctuation(self):
        ws = W("okay, so what happened")
        out = apply_restored_text(ws, "Okay. So what happened?".split())
        assert texts(out) == ["Okay.", "So", "what", "happened?"]

    def test_keeps_closing_quotes_and_inner_apostrophes(self):
        ws = [Word('stop"', 0, 0.3), Word("that's", 0.4, 0.7), Word("it", 0.8, 1.0)]
        out = apply_restored_text(ws, ["stop.", "That's", "it."])
        assert texts(out) == ['stop."', "That's", "it."]

    def test_mixed_case_and_acronyms_preserved(self):
        ws = [Word("my", 0, 0.2), Word("iPhone", 0.3, 0.6), Word("from", 0.7, 0.9), Word("NASA", 1, 1.3)]
        out = apply_restored_text(ws, ["My", "Iphone", "from", "Nasa."])
        assert texts(out) == ["My", "iPhone", "from", "NASA."]

    def test_wrong_capital_lowered(self):
        ws = W("and Then we left")
        out = apply_restored_text(ws, "And then we left.".split())
        assert texts(out) == ["And", "then", "we", "left."]

    def test_different_tokenisation_same_letters(self):
        ws = W("at 2 30 a.m i left")
        out = apply_restored_text(ws, ["at", "2", "30", "a.", "m.", "I", "left."])
        assert texts(out) == ["at", "2", "30", "a.m.", "I", "left."]
        ws2 = [Word("gon", 0, 0.1), Word("na", 0.1, 0.2), Word("go", 0.3, 0.5)]
        out2 = apply_restored_text(ws2, ["Gonna,", "go."])
        assert texts(out2) == ["Gon", "na,", "go."]

    def test_empty_inputs(self):
        assert apply_restored_text([], ["a"]) == []
        ws = W("a b")
        assert texts(apply_restored_text(ws, [])) == ["a", "b"]


# =============================================================================== heuristic
class TestHeuristic:
    def test_adds_full_stop_at_long_pause_and_capitalises(self):
        text = " ".join(f"w{i}" for i in range(30))
        ws = W(text, pauses={14: 0.9})
        out = heuristic_restore(ws, "en")
        assert out[14].text == "w14."
        assert out[15].text == "W15"
        assert timings(out) == timings(ws)

    def test_no_break_after_function_word(self):
        words = ["word"] * 30
        words[14] = "the"
        ws = W(" ".join(words), pauses={14: 1.0})
        out = heuristic_restore(ws, "en")
        assert out[14].text == "the"
        assert not any(w.text.endswith(".") for w in out[:-1])

    def test_short_runs_untouched(self):
        ws = W("we went home and then we slept", pauses={2: 1.0})
        assert texts(heuristic_restore(ws, "en")) == texts(ws)

    def test_punctuated_text_untouched(self):
        ws = W("I took a taxi home. " * 10)
        assert texts(heuristic_restore(ws, "en")) == texts(ws)

    def test_english_truecasing_in_runs(self):
        ws = W(RUN_ON)
        out = heuristic_restore(ws, "en")
        assert "I" in texts(out) and "i" not in texts(out)
        assert out[0].text == "What"                   # start of the run capitalised

    def test_am_pm_fixed(self):
        ws = W("we got out at 2 30 a.m and then " + " ".join(["went"] * 25))
        out = heuristic_restore(ws, "en")
        assert "a.m." in texts(out)

    def test_replaces_trailing_comma(self):
        words = ["word"] * 30
        words[10] = "there,"
        out = heuristic_restore(W(" ".join(words), pauses={10: 1.0}), "en")
        assert out[10].text == "there."

    def test_second_pass_splits_very_long_runs_at_weaker_pauses(self):
        # Pause at 20 is too weak for the first pass (< 0.7 s); after the strong pause at 10 the
        # rest is still 59 words long, so the second pass splits it at its longest pause.
        ws = W(" ".join(f"w{i}" for i in range(70)), pauses={10: 0.9, 35: 0.5, 50: 0.3})
        out = heuristic_restore(ws, "en")
        assert out[10].text == "w10." and out[35].text == "w35."
        assert out[50].text == "w50"                   # 0.3 s is below the second-pass threshold

    def test_chinese_uses_ideographic_full_stop(self):
        ws = [Word(ch, i * 0.2, i * 0.2 + 0.15) for i, ch in enumerate("我们今天去了市场买了很多东西然后回家做饭吃饭睡觉了")]
        ws[9] = Word(ws[9].text, ws[9].start, ws[9].end)
        for w in ws[10:]:
            w.start += 1.0
            w.end += 1.0
        out = heuristic_restore(ws, "zh")
        assert out[9].text.endswith("。")

    def test_thai_inserts_nothing(self):
        ws = [Word("คำ", i * 0.4, i * 0.4 + 0.3) for i in range(30)]
        for w in ws[15:]:
            w.start += 1.0
            w.end += 1.0
        assert texts(heuristic_restore(ws, "th")) == texts(ws)

    def test_casing_cue_adds_missing_full_stop(self):
        ws = W("she told me her mom was like a druggie She was just giving me information.")
        out = heuristic_restore(ws, "en")
        assert out[8].text == "druggie."
        ws2 = W("I talked to Dina She said no.")
        assert texts(heuristic_restore(ws2, "en")) == texts(ws2)     # after a name: unreliable
        ws3 = W("I left the House yesterday.")
        assert texts(heuristic_restore(ws3, "en")) == texts(ws3)

    def test_input_not_mutated(self):
        ws = W(RUN_ON, pauses={10: 1.0})
        before = texts(ws)
        heuristic_restore(ws, "en")
        assert texts(ws) == before


# =============================================================================== restore (model)
class FakeModel:
    """Mimics PunctCapSegModelONNX: capitalises, adds '.' every 8 tokens and at the end."""
    instances: list = []
    returns_flat = False
    raise_on_infer = False

    def __init__(self, name):
        self.name = name
        self.calls: list[list[str]] = []
        FakeModel.instances.append(self)

    @classmethod
    def from_pretrained(cls, name):
        return cls(name)

    def infer(self, texts, apply_sbd=True):
        assert apply_sbd is True
        if FakeModel.raise_on_infer:
            raise RuntimeError("boom")
        self.calls.append(list(texts))
        out = []
        for t in texts:
            toks = t.split()
            assert all(tok == tok.lower() for tok in toks)               # lower-cased input
            assert not any(tok[-1] in ".,?!" for tok in toks)             # punctuation stripped
            sents, cur = [], []
            for i, tok in enumerate(toks):
                cur.append(tok)
                if len(cur) == 8 or i == len(toks) - 1:
                    s = " ".join(cur)
                    sents.append(s[0].upper() + s[1:] + ".")
                    cur = []
            out.append(" ".join(sents) if FakeModel.returns_flat else sents)
        return out


@pytest.fixture
def fake_punctuators(monkeypatch):
    FakeModel.instances = []
    FakeModel.returns_flat = False
    FakeModel.raise_on_infer = False
    pkg = types.ModuleType("punctuators")
    mod = types.ModuleType("punctuators.models")
    mod.PunctCapSegModelONNX = FakeModel
    pkg.models = mod
    monkeypatch.setitem(sys.modules, "punctuators", pkg)
    monkeypatch.setitem(sys.modules, "punctuators.models", mod)
    return FakeModel


def cfg(mode="auto"):
    return TranscriptionConfig(punctuation=mode)


class TestRestore:
    def test_off_returns_copy_unchanged(self, fake_punctuators):
        ws = W(RUN_ON)
        out = restore(ws, cfg("off"), "en", LogReporter())
        assert texts(out) == texts(ws) and out is not ws
        assert not fake_punctuators.instances

    def test_auto_skips_punctuated_text_without_loading(self, fake_punctuators):
        ws = W("I took a taxi home. I went in the house. " * 4)
        out = restore(ws, cfg("auto"), "en", LogReporter())
        assert texts(out) == texts(ws)
        assert not fake_punctuators.instances

    def test_auto_restores_only_broken_runs(self, fake_punctuators):
        good = "I took a taxi home. I went in the house and everything was fine. "
        ws = W(good + RUN_ON + ". " + good)
        out = restore(ws, cfg("auto"), "en", LogReporter())
        n_good = len(good.split())
        assert texts(out)[:n_good - punctuate.AUTO_MARGIN] == texts(ws)[:n_good - punctuate.AUTO_MARGIN]
        assert texts(out)[-n_good:] == texts(ws)[-n_good:]
        run = slice(n_good, n_good + len(RUN_ON.split()))
        assert texts(out)[run] != texts(ws)[run]
        assert sum(w.text.endswith(".") for w in out) > sum(w.text.endswith(".") for w in ws)
        assert timings(out) == timings(ws)
        assert fake_punctuators.instances[0].name == cfg().punctuation_model

    def test_always_restores_everything(self, fake_punctuators):
        ws = W("this is fine. " * 10)
        out = restore(ws, cfg("always"), "en", LogReporter())
        assert fake_punctuators.instances and fake_punctuators.instances[0].calls
        assert len(out) == len(ws)

    def test_long_input_uses_overlapping_windows(self, fake_punctuators):
        ws = W(" ".join(f"word{i}" for i in range(500)))
        out = restore(ws, cfg("auto"), "en", LogReporter())
        calls = [t for inst in fake_punctuators.instances for batch in inst.calls for t in batch]
        assert len(calls) == 3                                       # 500 words -> 3 windows
        lens = [len(t.split()) for t in calls]
        assert max(lens) <= punctuate.WINDOW_WORDS + 2 * punctuate.CONTEXT_WORDS
        # Windows overlap: the second window starts with context from the first core.
        first, second = calls[0].split(), calls[1].split()
        assert set(first) & set(second)
        assert len(out) == 500 and timings(out) == timings(ws)

    def test_window_edges_take_core_only(self, fake_punctuators):
        ws = W(" ".join(f"word{i}" for i in range(400)))
        out = restore(ws, cfg("auto"), "en", LogReporter())
        # Every word was assigned from exactly one window core: all words present once, and the
        # fake's per-window sentence ends do not double up at core boundaries.
        assert [w.text.rstrip(".").lower() for w in out] == [f"word{i}" for i in range(400)]

    def test_flat_string_output_supported(self, fake_punctuators):
        fake_punctuators.returns_flat = True
        out = restore(W(RUN_ON), cfg("auto"), "en", LogReporter())
        assert out[0].text[0].isupper() and any(w.text.endswith(".") for w in out)

    def test_import_failure_falls_back_to_heuristic(self, monkeypatch):
        monkeypatch.delitem(sys.modules, "punctuators", raising=False)
        monkeypatch.delitem(sys.modules, "punctuators.models", raising=False)
        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name.startswith("punctuators"):
                raise ImportError("No module named 'punctuators'")
            return real_import(name, *a, **k)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        rep = LogReporter()
        ws = W(RUN_ON, pauses={13: 1.0})
        out = restore(ws, cfg("auto"), "en", rep)
        assert any(level == "warning" and "heuristic" in msg for level, msg in rep.logs)
        assert texts(out) == texts(heuristic_restore(ws, "en"))
        assert timings(out) == timings(ws)

    def test_model_load_failure_falls_back(self, fake_punctuators, monkeypatch):
        def bad(name):
            raise OSError("model not downloaded")
        monkeypatch.setattr(FakeModel, "from_pretrained", classmethod(lambda cls, n: bad(n)))
        rep = LogReporter()
        out = restore(W(RUN_ON), cfg("auto"), "en", rep)
        assert any(level == "warning" for level, _ in rep.logs)
        assert len(out) == len(RUN_ON.split())

    def test_inference_failure_falls_back(self, fake_punctuators):
        fake_punctuators.raise_on_infer = True
        rep = LogReporter()
        ws = W(RUN_ON)
        out = restore(ws, cfg("auto"), "en", rep)
        assert texts(out) == texts(heuristic_restore(ws, "en"))

    def test_unsupported_language_uses_heuristic(self, fake_punctuators):
        ws = W(RUN_ON, pauses={13: 1.0})
        out = restore(ws, cfg("auto"), "cy", LogReporter())           # Welsh: not in the model
        assert not fake_punctuators.instances
        assert texts(out) == texts(heuristic_restore(ws, "cy"))

    def test_no_space_language_uses_heuristic(self, fake_punctuators):
        ws = [Word("字", i * 0.2, i * 0.2 + 0.15) for i in range(40)]
        restore(ws, cfg("always"), "zh", LogReporter())
        assert not fake_punctuators.instances

    def test_model_supports(self):
        assert punctuate.model_supports("en") and punctuate.model_supports("ar")
        assert punctuate.model_supports("pt-BR")
        assert not punctuate.model_supports("ja") and not punctuate.model_supports("th")
        assert len(punctuate.MODEL_LANGUAGES) == 47
