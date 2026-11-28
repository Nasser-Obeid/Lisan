"""transcribe_worker control flow against fake faster_whisper / ctranslate2 modules (the real ones
are not installed here): compute-type ladder, OOM and cuDNN fallbacks, kwargs, prompt, turbo."""
from __future__ import annotations

import sys
import types

import pytest

from lisan.config import TranscriptionConfig
from lisan.core import gpu, transcribe
from lisan.progress import CallbackReporter


class FakeWord:
    def __init__(self, word, start, end, p=0.9):
        self.word, self.start, self.end, self.probability = word, start, end, p


class FakeSeg:
    def __init__(self, start, end, words):
        self.start, self.end, self.words = start, end, words


class FakeInfo:
    language, language_probability, duration = "en", 0.97, 4.0


def install_fakes(monkeypatch, behaviour, cuda_devices=1, supported=("float16", "int8_float16", "int8")):
    """behaviour(device, compute_type) -> None or an exception to raise (at transcribe time)."""
    log: dict = {"loads": [], "kwargs": []}
    fw = types.ModuleType("faster_whisper")
    utils = types.ModuleType("faster_whisper.utils")
    utils._MODELS = {"large-v3": "Systran/faster-whisper-large-v3",
                     "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo"}

    class WhisperModel:
        def __init__(self, path, device="auto", compute_type="default", cpu_threads=0, **kw):
            log["loads"].append((path, device, compute_type))
            self.device, self.ct = device, compute_type

        def transcribe(self, audio, language=None, task="transcribe", beam_size=5, best_of=5,
                       temperature=0.0, word_timestamps=False, vad_filter=False, vad_parameters=None,
                       condition_on_previous_text=True, no_speech_threshold=0.6, log_prob_threshold=-1.0,
                       compression_ratio_threshold=2.4, hallucination_silence_threshold=None,
                       initial_prompt=None, hotwords=None):
            log["kwargs"].append(dict(language=language, beam_size=beam_size, best_of=best_of,
                                      word_timestamps=word_timestamps, vad_filter=vad_filter,
                                      vad_parameters=vad_parameters, initial_prompt=initial_prompt,
                                      hotwords=hotwords, condition=condition_on_previous_text,
                                      hallu=hallucination_silence_threshold, temperature=temperature))
            err = behaviour(self.device, self.ct)

            def gen():
                if err is not None:
                    raise err        # like faster-whisper: errors surface while iterating
                yield FakeSeg(0.0, 1.5, [FakeWord(" Hello", 0.1, 0.5), FakeWord(" world.", 0.6, 1.2)])
                yield FakeSeg(2.0, 3.5, [FakeWord(" Again", 2.1, 2.6), FakeWord(" ", 2.6, 2.7)])
            return gen(), FakeInfo()

        def detect_language(self, audio=None, vad_filter=False, **kw):
            return ("en", 0.95, [("en", 0.95)])

    def decode_audio(path, sampling_rate=16000):
        return [0.0] * 16

    class BatchedInferencePipeline:
        def __init__(self, model):
            self.model = model

        def transcribe(self, audio, batch_size=8, **kw):
            log["batched"] = batch_size
            return self.model.transcribe(audio, **kw)

    fw.WhisperModel, fw.decode_audio, fw.BatchedInferencePipeline, fw.utils = (
        WhisperModel, decode_audio, BatchedInferencePipeline, utils)
    ct2 = types.ModuleType("ctranslate2")
    ct2.get_cuda_device_count = lambda: cuda_devices
    ct2.get_supported_compute_types = lambda dev: set(supported)
    monkeypatch.setitem(sys.modules, "faster_whisper", fw)
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
    monkeypatch.setitem(sys.modules, "ctranslate2", ct2)
    monkeypatch.setattr(gpu, "free_vram_gb", lambda *a, **k: 11.0)
    monkeypatch.setattr(transcribe, "_local_model_path", lambda m, r: transcribe.resolve_model_id(m))
    return log


def run(cfg: TranscriptionConfig):
    logs = []
    rep = CallbackReporter(lambda k, p: logs.append((k, p)))
    out = transcribe.transcribe_worker("audio.wav", vars(cfg).copy(), rep)
    return out, [p["message"] for k, p in logs if k == "log"], [p for k, p in logs if k == "progress"]


def test_happy_path_kwargs_and_words(monkeypatch):
    log = install_fakes(monkeypatch, lambda d, c: None)
    out, msgs, prog = run(TranscriptionConfig(language="en", names_and_terms="Lisan, DaVinci Resolve"))
    assert out["device"] == "cuda" and out["compute_type"] == "float16"
    assert [w["text"] for w in out["words"]] == ["Hello", "world.", "Again"]      # empty token dropped
    assert out["segments"] == [{"start": 0.0, "end": 1.5}, {"start": 2.0, "end": 3.5}]
    assert out["language"] == "en" and out["duration"] == 4.0
    kw = log["kwargs"][0]
    assert kw["word_timestamps"] and kw["vad_filter"] and kw["best_of"] == 5 and not kw["condition"]
    assert kw["vad_parameters"] == {"threshold": 0.35, "min_silence_duration_ms": 400, "speech_pad_ms": 200}
    assert kw["hallu"] == 2.0 and kw["temperature"][0] == 0.0
    assert kw["hotwords"] == "Lisan, DaVinci Resolve"
    assert kw["initial_prompt"].startswith("Hello,") and "DaVinci" in kw["initial_prompt"]
    assert log["loads"][0][0] == "Systran/faster-whisper-large-v3"
    assert prog[-1]["fraction"] == 1.0


def test_oom_falls_down_the_ladder(monkeypatch):
    def beh(dev, ct):
        if dev == "cuda" and ct == "float16":
            return RuntimeError("CUDA failed with error out of memory")
    log = install_fakes(monkeypatch, beh)
    out, msgs, _ = run(TranscriptionConfig(language="en"))
    assert [l[1:] for l in log["loads"]] == [("cuda", "float16"), ("cuda", "int8_float16")]
    assert out["compute_type"] == "int8_float16"
    assert any("Out of GPU memory" in m for m in msgs)


def test_cudnn_error_goes_straight_to_cpu(monkeypatch):
    def beh(dev, ct):
        if dev == "cuda":
            return RuntimeError("Unable to load any of {libcudnn_ops.so.9.1.0, libcudnn_ops.so.9}")
    log = install_fakes(monkeypatch, beh)
    out, msgs, _ = run(TranscriptionConfig(language="en"))
    assert [l[1:] for l in log["loads"]] == [("cuda", "float16"), ("cpu", "int8")]
    assert out["device"] == "cpu"
    assert any("cuDNN not found, falling back to CPU" in m and "TROUBLESHOOTING" in m for m in msgs)


def test_other_errors_propagate(monkeypatch):
    install_fakes(monkeypatch, lambda d, c: KeyError("boom"))
    with pytest.raises(KeyError):
        run(TranscriptionConfig(language="en"))


def test_low_vram_starts_lower_and_no_cuda_uses_cpu(monkeypatch):
    install_fakes(monkeypatch, lambda d, c: None)
    monkeypatch.setattr(gpu, "free_vram_gb", lambda *a, **k: 3.4)
    out, msgs, _ = run(TranscriptionConfig(language="en"))
    assert out["compute_type"] == "int8_float16"          # 4.5*0.6+0.5 = 3.2 <= 3.4
    log2 = install_fakes(monkeypatch, lambda d, c: None, cuda_devices=0)
    out2, msgs2, _ = run(TranscriptionConfig(language="en"))
    assert out2["device"] == "cpu" and log2["loads"][0][1] == "cpu"


def test_auto_language_detection_and_batched_turbo(monkeypatch):
    log = install_fakes(monkeypatch, lambda d, c: None)
    out, msgs, _ = run(TranscriptionConfig(model="large-v3-turbo", language="auto", batched=True,
                                           batch_size=4))
    assert log["loads"][0][0] == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert log["batched"] == 4
    assert log["kwargs"][0]["language"] == "en"            # detected first, then forced
    assert out["language_probability"] == pytest.approx(0.95)
    assert any("Detected language" in m for m in msgs)


def test_plan_levels_explicit_and_cpu():
    rep = CallbackReporter(lambda k, p: None)
    assert transcribe.plan_levels(TranscriptionConfig(device="cpu"), True, 12, rep) == [("cpu", "int8")]
    lv = transcribe.plan_levels(TranscriptionConfig(compute_type="int8_float16"), True, 12, rep)
    assert lv == [("cuda", "int8_float16"), ("cuda", "int8"), ("cpu", "int8")]
    lv = transcribe.plan_levels(TranscriptionConfig(), True, 12, rep, supported={"int8", "float32"})
    assert lv[0] == ("cuda", "int8")
    assert transcribe.plan_levels(TranscriptionConfig(), True, 1.0, rep) == [("cpu", "int8")]


def test_build_prompt():
    assert transcribe.build_prompt("ar", "").startswith("مرحبا")
    assert transcribe.build_prompt(None, "Lisan") == "Lisan"
    assert transcribe.build_prompt("xx", "") == ""


def test_english_only_model_skips_language_detection(monkeypatch):
    log = install_fakes(monkeypatch, lambda d, c: None)
    fw = sys.modules["faster_whisper"]
    fw.WhisperModel.model = types.SimpleNamespace(is_multilingual=False)   # like distil-large-v3
    fw.WhisperModel.detect_language = lambda self, **kw: ("nl", 0.4, [])  # garbage from an .en model
    out, msgs, _ = run(TranscriptionConfig(model="distil-large-v3", language="auto"))
    assert out["language"] == "en" and log["kwargs"][0]["language"] == "en"


def test_batched_oom_also_halves_batch_size(monkeypatch):
    def beh(dev, ct):
        if dev == "cuda" and ct == "float16":
            return RuntimeError("CUDA failed with error out of memory")
    log = install_fakes(monkeypatch, beh)
    out, msgs, _ = run(TranscriptionConfig(language="en", batched=True, batch_size=8))
    assert out["compute_type"] == "int8_float16" and log["batched"] == 4
    rep = CallbackReporter(lambda k, p: None)
    # batched decoding needs more VRAM: 4.5 + 1.6 (batch 16) + 0.5 > 6 GB -> start lower
    lv = transcribe.plan_levels(TranscriptionConfig(batched=True, batch_size=16), True, 6.0, rep)
    assert lv[0] == ("cuda", "int8_float16")
