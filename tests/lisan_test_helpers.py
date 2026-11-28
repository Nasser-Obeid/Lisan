"""Top-level, importable helpers for tests that spawn real worker subprocesses.

Spawned children import functions by module path, so these cannot live inside test files'
local scopes. tests/conftest.py puts this folder on sys.path (inherited by spawned children).
"""
from __future__ import annotations

import os
import signal
import time

# ----------------------------------------------------------------------------- toy workers


def toy_square(x, steps, reporter):
    reporter.log(f"squaring {x}")
    for i in range(steps):
        reporter.progress((i + 1) / steps, f"step {i + 1}")
        time.sleep(0.12)   # longer than QueueReporter's 0.1 s throttle
    return {"value": x * x, "pid": os.getpid()}


def toy_raise(message, reporter):
    reporter.log("about to fail", "warning")
    raise ValueError(message)


def toy_oom(reporter):
    raise RuntimeError("CUDA failed with error out of memory (CUDA_ERROR_OUT_OF_MEMORY)")


def toy_sleep(seconds, reporter):
    reporter.log("sleeping")
    time.sleep(seconds)
    return "woke up"


def toy_exit(code, reporter):
    reporter.log("exiting hard")
    os._exit(code)


def toy_sigkill(reporter):
    reporter.log("simulating the OOM killer")
    os.kill(os.getpid(), signal.SIGKILL)
    time.sleep(5)


def toy_env(reporter):
    return {"PYTORCH_CUDA_ALLOC_CONF": os.environ.get("PYTORCH_CUDA_ALLOC_CONF")}


# ----------------------------------------------------------------------------- pipeline fakes
FAKE_TEXT = ("Hello there, my good friend. This is a short test of the subtitles. "
             "We check the timing now")


def fake_words(duration: float = 4.0) -> list[dict]:
    toks = FAKE_TEXT.split()
    span = (duration - 0.4) / len(toks)
    out, t = [], 0.2
    for tok in toks:
        out.append({"text": tok, "start": round(t, 3), "end": round(t + span * 0.85, 3), "prob": 0.95})
        t += span
    return out


def fake_transcribe(audio_path, cfg_dict, reporter):
    assert os.path.isfile(audio_path), audio_path
    reporter.log("fake whisper running")
    words = fake_words()
    for i in range(3):
        reporter.progress((i + 1) / 3, "fake")
    return {"language": "en", "language_probability": 0.99, "duration": 4.0, "words": words,
            "segments": [{"start": 0.2, "end": 3.8}], "model": cfg_dict.get("model", "fake"),
            "device": "cpu", "compute_type": "int8"}


def failing_transcribe(audio_path, cfg_dict, reporter):
    raise AssertionError("transcription should have come from the cache")


_FAKE_AR = ["مرحبا", "صديقي", "هذا", "اختبار", "قصير", "للترجمة", "نتحقق", "من", "التوقيت", "الآن"]


def fake_segment(seg: str, lang: str) -> str:
    n = max(1, len(seg.split()))
    if lang == "ar":
        return " ".join(_FAKE_AR[i % len(_FAKE_AR)] for i in range(n))
    return "FR " + seg


def fake_translate_worker(items_dicts, source_lang, cfg_dict, cache_dir, reporter):
    assert os.path.isdir(cache_dir)
    out = {}
    for lang in cfg_dict["target_languages"]:
        reporter.log(f"fake translating to {lang}")
        out[lang] = {d["sentence_id"]: [fake_segment(c, lang) for c in d["chunks"]] for d in items_dicts}
    return out
