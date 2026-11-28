"""faster-whisper transcription with automatic compute-type / device fallback.

Runs INSIDE a worker subprocess (see worker.run_in_subprocess). Heavy imports stay inside functions.
Fallback ladder: cuda float16 -> cuda int8_float16 -> cuda int8 -> cpu int8, triggered by
out-of-memory errors or CUDA library load errors. The starting level is chosen from free VRAM.
"""
from __future__ import annotations

import inspect
import os
import time
from typing import Any

from .. import catalog, languages
from ..config import TranscriptionConfig, dataclass_from_dict
from ..progress import Reporter
from . import gpu

TURBO_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
WHISPER_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]

CUDA_LADDER = ["float16", "int8_float16", "int8"]
# rough VRAM factor of each compute type relative to the float16 hint in the catalog
_VRAM_FACTOR = {"float16": 1.0, "float32": 2.0, "int8_float16": 0.6, "int8_float32": 0.75, "int8": 0.55}

# Well-punctuated sentences in the spoken language nudge Whisper into writing punctuation.
PUNCT_HINTS = {
    "en": "Hello, and welcome. This is a clear conversation, transcribed with correct punctuation and capitalization.",
    "es": "Hola, y bienvenidos. Esta es una conversación clara, transcrita con la puntuación correcta.",
    "fr": "Bonjour, et bienvenue. Voici une conversation claire, transcrite avec une ponctuation correcte.",
    "de": "Hallo, und willkommen. Dies ist ein klares Gespräch, mit korrekter Zeichensetzung transkribiert.",
    "it": "Ciao, e benvenuti. Questa è una conversazione chiara, trascritta con la punteggiatura corretta.",
    "pt": "Olá, e bem-vindos. Esta é uma conversa clara, transcrita com a pontuação correta.",
    "nl": "Hallo, en welkom. Dit is een duidelijk gesprek, getranscribeerd met correcte interpunctie.",
    "ru": "Здравствуйте, и добро пожаловать. Это ясный разговор, записанный с правильной пунктуацией.",
    "uk": "Вітаю, і ласкаво просимо. Це чітка розмова, записана з правильною пунктуацією.",
    "pl": "Cześć, witamy. To jest wyraźna rozmowa, zapisana z poprawną interpunkcją.",
    "tr": "Merhaba, hoş geldiniz. Bu, doğru noktalama işaretleriyle yazıya geçirilmiş net bir konuşmadır.",
    "ar": "مرحبا، وأهلا بكم. هذه محادثة واضحة، مكتوبة بعلامات ترقيم صحيحة.",
    "fa": "سلام، خوش آمدید. این یک گفتگوی واضح است که با نشانه‌گذاری درست نوشته شده است.",
    "he": "שלום, וברוכים הבאים. זוהי שיחה ברורה, מתומללת עם פיסוק נכון.",
    "hi": "नमस्ते, और आपका स्वागत है। यह एक स्पष्ट बातचीत है, सही विराम चिह्नों के साथ लिखी गई।",
    "zh": "你好，欢迎收看。这是一段清晰的对话，并配有正确的标点符号。",
    "ja": "こんにちは、ようこそ。これは正しい句読点で書き起こされた、はっきりとした会話です。",
    "ko": "안녕하세요, 환영합니다. 이것은 올바른 문장 부호로 받아쓴 명확한 대화입니다.",
    "vi": "Xin chào, và chào mừng. Đây là một cuộc trò chuyện rõ ràng, được ghi lại với dấu câu chính xác.",
    "id": "Halo, dan selamat datang. Ini adalah percakapan yang jelas, ditranskripsi dengan tanda baca yang benar.",
    "sv": "Hej, och välkommen. Det här är ett tydligt samtal, transkriberat med korrekt interpunktion.",
    "el": "Γεια σας, και καλώς ήρθατε. Αυτή είναι μια καθαρή συζήτηση, με σωστή στίξη.",
}


# ----------------------------------------------------------------------------- helpers
def _fmt(t: float) -> str:
    t = max(0, int(t))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def vram_hint_gb(model: str) -> float:
    base = os.path.basename(model.rstrip("/\\")).lower()
    for m in catalog.WHISPER_MODELS:
        if m["id"] == model or m["id"] == base:
            return float(m["vram_gb"])
    for key, gb in (("turbo", 3.0), ("distil", 2.5), ("large", 4.5), ("medium", 2.5), ("small", 1.5),
                    ("base", 1.0), ("tiny", 1.0)):
        if key in base:
            return gb
    return 4.5


def build_prompt(language: str | None, names_and_terms: str) -> str:
    hint = PUNCT_HINTS.get(languages.whisper_code(language) if language else "", "")
    if not language:
        hint = ""   # unknown language: a hint in the wrong language could bias the transcript
    terms = " ".join((names_and_terms or "").split())
    return " ".join(p for p in (hint, terms) if p).strip()


def plan_levels(cfg: TranscriptionConfig, cuda_ok: bool, free_gb: float | None, reporter: Reporter,
                supported: set[str] | None = None) -> list[tuple[str, str]]:
    """Ordered (device, compute_type) attempts."""
    cpu_ct = cfg.compute_type if cfg.compute_type in ("int8", "float32", "int8_float32") else "int8"
    cpu = [("cpu", cpu_ct)]
    if cfg.device == "cpu":
        return cpu
    if not cuda_ok:
        if cfg.device == "cuda":
            reporter.log("No CUDA GPU is available to faster-whisper; using the CPU (much slower). "
                         "See docs/TROUBLESHOOTING.md.", "warning")
        else:
            reporter.log("No NVIDIA GPU detected; transcribing on the CPU (slower).")
        return cpu
    ladder = list(CUDA_LADDER)
    if cfg.compute_type not in ("auto", "", None):
        if cfg.compute_type in ladder:
            ladder = ladder[ladder.index(cfg.compute_type):]
        else:
            ladder = [cfg.compute_type] + ladder
    if supported:
        filtered = [c for c in ladder if c in supported]
        ladder = filtered or ladder
    if cfg.compute_type in ("auto", "", None) and free_gb is not None:
        hint = vram_hint_gb(cfg.model)
        if cfg.batched:   # batched decoding keeps batch_size windows in flight (~0.1 GB each)
            hint += 0.1 * max(1, int(cfg.batch_size or 1))
        start = None
        for i, ct in enumerate(ladder):
            if hint * _VRAM_FACTOR.get(ct, 1.0) + 0.5 <= free_gb:
                start = i
                break
        if start is None:
            reporter.log(f"Only {free_gb:.1f} GB of VRAM is free; Whisper '{cfg.model}' needs about "
                         f"{hint * 0.55 + 0.5:.1f} GB even in int8. Using the CPU. Close other GPU "
                         "programs or pick a smaller model for GPU speed.", "warning")
            return cpu
        if start > 0:
            reporter.log(f"{free_gb:.1f} GB VRAM free: starting with {ladder[start]} to fit in memory.")
        ladder = ladder[start:]
    return [("cuda", ct) for ct in ladder] + cpu


def resolve_model_id(model: str) -> str:
    """Map a size name / alias to something WhisperModel or the hub accepts."""
    m = (model or "large-v3").strip()
    if os.path.isdir(m):
        return m
    try:
        from faster_whisper import utils as fw_utils  # type: ignore
        known = getattr(fw_utils, "_MODELS", {}) or {}
    except Exception:
        known = {}
    if m in known:
        return known[m]
    if m in ("large-v3-turbo", "turbo"):
        return TURBO_REPO
    return m


def _local_model_path(model: str, reporter: Reporter) -> str:
    """Download through hub.ensure_model (with progress). Falls back to the plain id on failure."""
    resolved = resolve_model_id(model)
    if os.path.isdir(resolved) or "/" not in resolved:
        return resolved if os.path.isdir(resolved) else model
    try:
        from .hub import ensure_model
        return ensure_model(resolved, reporter, allow_patterns=WHISPER_FILES, required=["model.bin"],
                            label=f"Whisper {model}")
    except Exception as e:
        reporter.log(f"Model download helper failed ({e}); letting faster-whisper download it.", "warning")
        return resolved


def _load_model(model_path: str, fallback_id: str, device: str, compute_type: str, reporter: Reporter):
    from faster_whisper import WhisperModel  # type: ignore
    cpu_threads = max(1, min(8, (os.cpu_count() or 4)))
    kwargs: dict[str, Any] = {"device": device, "compute_type": compute_type}
    if device == "cpu":
        kwargs["cpu_threads"] = cpu_threads
    try:
        return WhisperModel(model_path, **kwargs)
    except ValueError as e:
        if "invalid model size" in str(e).lower() and "turbo" in fallback_id.lower():
            reporter.log(f"faster-whisper does not know '{fallback_id}'; using {TURBO_REPO}.")
            return WhisperModel(TURBO_REPO, **kwargs)
        raise


def _filter_kwargs(fn, kwargs: dict) -> dict:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return kwargs
    if any(p.kind == p.VAR_KEYWORD for p in params.values()):
        return kwargs
    return {k: v for k, v in kwargs.items() if k in params}


def _run_once(model, audio, cfg: TranscriptionConfig, language: str | None, reporter: Reporter,
              detected: tuple[str, float] | None) -> dict:
    prompt = build_prompt(language, cfg.names_and_terms)
    kwargs: dict[str, Any] = dict(
        language=language,
        task="transcribe",
        beam_size=max(1, int(cfg.beam_size)),
        best_of=5,
        temperature=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
        word_timestamps=True,
        vad_filter=bool(cfg.vad) or bool(cfg.batched),
        vad_parameters=dict(threshold=float(cfg.vad_threshold),
                            min_silence_duration_ms=int(cfg.vad_min_silence_ms),
                            speech_pad_ms=int(cfg.vad_speech_pad_ms)),
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
        hallucination_silence_threshold=2.0,
        initial_prompt=prompt or None,
    )
    if not kwargs["vad_filter"]:
        kwargs.pop("vad_parameters")
    terms = " ".join((cfg.names_and_terms or "").split())
    if cfg.batched:
        from faster_whisper import BatchedInferencePipeline  # type: ignore
        runner = BatchedInferencePipeline(model=model)
        kwargs["batch_size"] = max(1, int(cfg.batch_size))
    else:
        runner = model
    params = {}
    try:
        params = inspect.signature(runner.transcribe).parameters
    except (TypeError, ValueError):
        pass
    if terms and "hotwords" in params:
        kwargs["hotwords"] = terms
    kwargs = _filter_kwargs(runner.transcribe, kwargs)

    segments, info = runner.transcribe(audio, **kwargs)
    duration = float(getattr(info, "duration", 0.0) or 0.0)
    words: list[dict] = []
    seg_bounds: list[dict] = []
    reporter.progress(0.0, f"0:00 / {_fmt(duration)}")
    for seg in segments:            # generator: consume it fully BEFORE the model is deleted
        seg_bounds.append({"start": round(float(seg.start), 3), "end": round(float(seg.end), 3)})
        for w in (getattr(seg, "words", None) or []):
            text = (w.word or "").strip()
            if not text:
                continue
            words.append({"text": text, "start": round(float(w.start), 3), "end": round(float(w.end), 3),
                          "prob": round(float(getattr(w, "probability", 1.0) or 1.0), 3)})
        if duration > 0:
            reporter.progress(min(1.0, float(seg.end) / duration), f"{_fmt(seg.end)} / {_fmt(duration)}")
    reporter.progress(1.0, f"{_fmt(duration)} / {_fmt(duration)}")
    lang = getattr(info, "language", None) or language or "en"
    prob = float(getattr(info, "language_probability", 1.0) or 1.0)
    if detected and not language:
        lang, prob = detected
    return {"language": lang, "language_probability": prob, "duration": duration,
            "words": words, "segments": seg_bounds}


def _detect_language(model, audio_path: str, reporter: Reporter):
    """Detect the language first so the punctuation hint can be in the right language."""
    if not hasattr(model, "detect_language"):
        return None, None
    # English-only checkpoints (distil-large-v3, *.en): faster-whisper itself forces "en" for them,
    # and their language head is meaningless. Detecting here would mislabel the transcript.
    if not getattr(getattr(model, "model", None), "is_multilingual", True):
        return None, ("en", 1.0)
    try:
        from faster_whisper import decode_audio  # type: ignore
        audio = decode_audio(audio_path, sampling_rate=16000)
        res = model.detect_language(audio=audio, vad_filter=True)
        lang, prob = res[0], float(res[1])
        return audio, (lang, prob)
    except Exception as e:
        reporter.log(f"Language pre-detection skipped ({type(e).__name__}).", "info")
        return None, None


# ----------------------------------------------------------------------------- entry point
def transcribe_worker(audio_path: str, cfg_dict: dict, reporter: Reporter) -> dict:
    """Subprocess entry. Returns {"language", "language_probability", "duration", "words",
    "segments", "model", "device", "compute_type"}."""
    cfg = dataclass_from_dict(TranscriptionConfig, cfg_dict)
    model_name = (cfg.model or "large-v3").strip()
    language = None if (cfg.language or "auto") == "auto" else languages.whisper_code(cfg.language)

    cuda_ok, supported = False, None
    try:
        import ctranslate2  # type: ignore
        cuda_ok = ctranslate2.get_cuda_device_count() > 0
        if cuda_ok:
            try:
                supported = set(ctranslate2.get_supported_compute_types("cuda"))
            except Exception:
                supported = None
    except Exception as e:
        if gpu.is_cuda_lib_error(e):
            reporter.log(f"CUDA unavailable ({gpu.describe_cuda_lib_error(e)}); using the CPU - "
                         "see docs/TROUBLESHOOTING.md", "warning")
        cuda_ok = False
    free = gpu.free_vram_gb() if cuda_ok else None
    levels = plan_levels(cfg, cuda_ok, free, reporter, supported)

    model_path = _local_model_path(model_name, reporter)
    last_err = ""
    for i, (device, ct) in enumerate(levels):
        model = None
        try:
            t0 = time.monotonic()
            reporter.log(f"Loading Whisper {model_name} ({ct}) on {device}...")
            model = _load_model(model_path, model_name, device, ct, reporter)
            reporter.log(f"Loaded Whisper {model_name} ({ct}) on {device} in {time.monotonic() - t0:.0f} s")
            audio: Any = audio_path
            detected = None
            if language is None:
                arr, detected = _detect_language(model, audio_path, reporter)
                if arr is not None:
                    audio = arr
                if detected:
                    reporter.log(f"Detected language: {languages.name(detected[0])} ({detected[1]:.0%})")
            lang_for_run = language or (detected[0] if detected else None)
            out = _run_once(model, audio, cfg, lang_for_run, reporter, detected)
            out.update({"model": model_name, "device": device, "compute_type": ct})
            if language is None and detected:
                out["language"], out["language_probability"] = detected
            return out
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"   # never keep the exception: its traceback pins the model
            nxt = levels[i + 1] if i + 1 < len(levels) else None
            if nxt is None:
                raise
            if gpu.is_oom_error(e):
                reporter.log(f"Out of GPU memory with {ct} on {device}; retrying with "
                             f"{nxt[1]} on {nxt[0]}.", "warning")
                if cfg.batched and int(cfg.batch_size) > 1:
                    cfg.batch_size = max(1, int(cfg.batch_size) // 2)   # batches cost VRAM too
                    reporter.log(f"Whisper batch size reduced to {cfg.batch_size}.", "warning")
            elif gpu.is_cuda_lib_error(e):
                what = gpu.describe_cuda_lib_error(e)
                if nxt[0] == "cuda":
                    nxt = ("cpu", levels[-1][1])
                    levels[i + 1:] = [nxt]
                reporter.log(f"{what}, falling back to CPU - see "
                             f"docs/TROUBLESHOOTING.md ({str(e)[:160]})", "warning")
            elif isinstance(e, ValueError) and "compute type" in str(e).lower():
                reporter.log(f"{ct} is not supported on this device; trying {nxt[1]} on {nxt[0]}.")
            else:
                raise
        finally:
            if model is not None:
                del model
            gpu.release_memory()
    raise RuntimeError(f"Transcription failed: {last_err}")
