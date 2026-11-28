"""Orchestrates a job: transcribe_video() -> produce_outputs(); run_job() does both.

Model stages run in spawned subprocesses (worker.run_in_subprocess). Every stage saves its
result in ``<output>/.lisan/`` so a crash, an OOM or a cancel never loses finished work:

    .lisan/words.json            raw Whisper result        (key: video + transcription settings)
    .lisan/words.punct.json      words after punctuation   (key: + punctuation settings)
    .lisan/transcript.json       sentences (editable)      (key: + segmentation settings)
    .lisan/transcript.meta.json  the keys above
    .lisan/translations.<lang>.json   translation cache (translate/cache.py)
    .lisan/job.log
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Optional

from .. import languages
from ..config import JobConfig, resolve_output_dir, work_dir
from ..models import JobResult, Sentence, Transcript, TranslationItem, Word
from ..progress import Cancelled, CancelToken, NullReporter, Reporter, StageCounter
from . import audio
from .worker import WorkerError, run_in_subprocess

TRANSCRIBE_STAGES = ["Preparing audio", "Transcribing", "Restoring punctuation", "Building sentences"]
CACHE_FORMAT = 1
_SOURCE_ALIASES = ("src", "source", "original", "orig")


# ============================================================================ job log reporter
class JobLogReporter(Reporter):
    """Forwards to ``inner`` and appends stages/logs (not progress ticks) to ``.lisan/job.log``."""

    def __init__(self, inner: Reporter | None, log_path: str | Path) -> None:
        self.inner = inner or NullReporter()
        self.path = Path(log_path)
        self._f = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._f = open(self.path, "a", encoding="utf-8")
        except OSError:
            self._f = None

    def _write(self, line: str) -> None:
        if self._f is None:
            return
        try:
            self._f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {line}\n")
            self._f.flush()
        except (OSError, ValueError):
            pass

    def stage(self, name: str, index: int, total: int) -> None:
        self._write(f"== [{index}/{total}] {name}")
        self.inner.stage(name, index, total)

    def progress(self, fraction: float, message: str = "") -> None:
        self.inner.progress(fraction, message)

    def log(self, message: str, level: str = "info") -> None:
        self._write(f"{level.upper():7} {message}")
        self.inner.log(message, level)

    def write_raw(self, text: str) -> None:
        self._write(text)

    def close(self) -> None:
        if self._f is not None:
            try:
                self._f.close()
            except OSError:
                pass
            self._f = None


def _with_log(reporter: Reporter | None, wd: Path) -> tuple[Reporter, bool]:
    if isinstance(reporter, JobLogReporter):
        return reporter, False
    return JobLogReporter(reporter, wd / "job.log"), True


# ============================================================================ helpers
def _out_dir(video: str, cfg: JobConfig) -> Path:
    """Absolute output folder for one video (so every path in JobResult is absolute)."""
    return Path(os.path.abspath(resolve_output_dir(video, cfg.output)))


def _sha(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
                        .encode("utf-8")).hexdigest()


def _video_identity(video: str) -> dict:
    try:
        st = os.stat(video)
        return {"name": Path(video).name, "size": st.st_size, "mtime": int(st.st_mtime)}
    except OSError:
        return {"name": Path(video).name}


def cache_keys(video: str, cfg: JobConfig) -> dict:
    """Hashes of the settings that affect each cached stage."""
    t = cfg.transcription
    whisper = {"video": _video_identity(video), "model": t.model, "language": t.language,
               "beam_size": t.beam_size, "vad": t.vad, "vad_threshold": t.vad_threshold,
               "vad_min_silence_ms": t.vad_min_silence_ms, "vad_speech_pad_ms": t.vad_speech_pad_ms,
               "names_and_terms": t.names_and_terms.strip(), "audio_cleanup": t.audio_cleanup,
               "batched": t.batched, "v": CACHE_FORMAT}
    wk = _sha(whisper)
    pk = _sha({"w": wk, "punctuation": t.punctuation, "punctuation_model": t.punctuation_model})
    sk = _sha({"p": pk, "segmentation": dataclasses.asdict(cfg.segmentation)})
    return {"whisper": wk, "punct": pk, "transcript": sk}


def _load_keyed(path: Path, key: str) -> Any:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("key") == key:
            return d.get("data")
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _save_keyed(path: Path, key: str, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"key": key, "data": data}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def save_transcript(video: str, cfg: JobConfig, transcript: Transcript) -> str:
    """Save the transcript (+ settings keys) so later runs reuse it. Returns its path."""
    wd = work_dir(_out_dir(video, cfg))
    path = wd / "transcript.json"
    transcript.save(path)
    keys = cache_keys(video, cfg)
    meta = {"key": keys["transcript"], "whisper_key": keys["whisper"], "punct_key": keys["punct"],
            "saved": time.time()}
    (wd / "transcript.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return str(path)


def _load_cached_transcript(wd: Path, keys: dict, reporter: Reporter) -> Optional[Transcript]:
    path = wd / "transcript.json"
    if not path.exists():
        return None
    try:
        meta = json.loads((wd / "transcript.meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = None
    try:
        t = Transcript.load(path)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    edited = any(s.edited for s in t.sentences)
    if meta and meta.get("key") == keys["transcript"]:
        return t
    if edited and (meta is None or meta.get("whisper_key") == keys["whisper"]):
        reporter.log("Keeping your edited transcript (settings changed since, but your edits win).",
                     "info")
        return t
    return None


def clear_cache(video: str, cfg: JobConfig, transcript: bool = True, translations: bool = True) -> None:
    """Delete cached stage results for one video (CLI --no-cache, GUI 'start over')."""
    wd = work_dir(_out_dir(video, cfg))
    names = []
    if transcript:
        names += ["words.json", "words.punct.json", "transcript.json", "transcript.meta.json"]
    for n in names:
        try:
            (wd / n).unlink()
        except OSError:
            pass
    if translations and wd.is_dir():
        for p in wd.glob("translations.*.json"):
            try:
                p.unlink()
            except OSError:
                pass


def _targets(cfg: JobConfig, source_lang: str, reporter: Reporter) -> list[str]:
    if (cfg.translation.backend or "none") == "none":
        if cfg.translation.target_languages:
            reporter.log("Translation is turned off, so only the original language is written.",
                         "warning")
        return []
    out: list[str] = []
    src = languages.get(source_lang).code
    for t in cfg.translation.target_languages:
        t = (t or "").strip()
        if not t or t in out:
            continue
        if languages.get(t).code == src:
            reporter.log(f"{languages.name(t)} is the spoken language; using the original subtitles "
                         "for it.", "info")
            continue
        out.append(t)
    return out


def _will_translate(cfg: JobConfig) -> bool:
    return (cfg.translation.backend or "none") != "none" and any(cfg.translation.target_languages)


def job_stage_names(cfg: JobConfig) -> list[str]:
    names = list(TRANSCRIBE_STAGES)
    if _will_translate(cfg):
        names.append("Translating")
    names.append("Writing subtitles")
    if cfg.output.burn:
        names.append("Burning subtitles")
    if cfg.output.embed:
        names.append("Embedding subtitles")
    return names


def any_output_selected(cfg: JobConfig) -> bool:
    o = cfg.output
    return bool(o.write_srt or o.write_vtt or o.write_ass or o.burn or o.embed)


def validate(video: str, cfg: JobConfig) -> list[str]:
    """Friendly early checks. Raises ValueError/FileNotFoundError; returns warnings."""
    warnings: list[str] = []
    p = Path(video)
    if not p.exists():
        raise FileNotFoundError(f"The file '{video}' does not exist (was it moved or renamed?).")
    if not p.is_file():
        raise ValueError(f"'{video}' is a folder, not a video file.")
    audio.ffmpeg_path()   # raises FFmpegNotFoundError with install instructions
    if not any_output_selected(cfg):
        raise ValueError("Nothing to produce: select at least one output (subtitle files, burn-in or "
                         "embedded tracks).")
    o = cfg.output
    if o.burn or o.embed:
        info = audio.probe(str(p))
        if not info.get("has_video"):
            if not (o.write_srt or o.write_vtt or o.write_ass):
                raise ValueError(f"'{p.name}' is an audio file, so subtitles cannot be burned or embedded "
                                 "into a picture. Choose subtitle files as the output, or use a video.")
            warnings.append(f"'{p.name}' is an audio file: burn-in and embedded tracks are skipped.")
    if o.burn and o.burn_languages:
        known = set(cfg.translation.target_languages) | set(_SOURCE_ALIASES)
        if cfg.transcription.language != "auto":
            known.add(cfg.transcription.language)
        unknown = [l for l in o.burn_languages if l not in known]
        if unknown:
            warnings.append("Burn language(s) not produced by this job: " + ", ".join(unknown))
    return warnings


# ============================================================================ worker entries
def _transcribe_entry():
    from .transcribe import transcribe_worker
    return transcribe_worker


def _punctuate_entry():
    from .punctuate import restore
    return restore


def _translate_entry():
    from ..translate import translate_worker
    return translate_worker


def _get_translator(tcfg, reporter):
    from ..translate import get_translator
    return get_translator(tcfg, reporter)


def _run_transcription(wav: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken,
                       wd: Path) -> dict:
    fn = _transcribe_entry()
    tcfg = cfg.transcription
    log_path = str(wd / "worker.log")
    try:
        return run_in_subprocess(fn, (wav, dataclasses.asdict(tcfg)), reporter, cancel, "Transcription",
                                 log_path=log_path)
    except WorkerError as e:
        # A child that died without answering (and was not killed for RAM) almost always means a
        # native CUDA/cuDNN failure; cuDNN's "Could not locate cudnn_*.dll" even exits with code 1.
        if (e.native_crash or (e.crashed and not e.is_oom)) and tcfg.device != "cpu":
            reporter.log(f"{e} Retrying the transcription on the CPU (slower).", "warning")
            cpu = dataclasses.replace(tcfg, device="cpu", compute_type="auto")
            return run_in_subprocess(fn, (wav, dataclasses.asdict(cpu)), reporter, cancel,
                                     "Transcription", log_path=log_path)
        if e.is_oom:
            raise WorkerError(f"{e.message}\nNot enough memory for Whisper '{tcfg.model}'. Close other "
                              "programs or choose a smaller model (e.g. large-v3-turbo).",
                              e.traceback_text, True, e.exitcode, e.crashed) from None
        raise


# ============================================================================ transcription
def transcribe_video(video: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken,
                     _stages: StageCounter | None = None) -> Transcript:
    """audio -> Whisper (subprocess) -> sanitize -> punctuation (subprocess if model) -> sentences.

    Saved as <out>/.lisan/transcript.json; a cached transcript with matching settings is reused.
    """
    video = str(video)
    cancel = cancel or CancelToken()
    out_dir = _out_dir(video, cfg)
    wd = work_dir(out_dir)
    wd.mkdir(parents=True, exist_ok=True)
    rep, own = _with_log(reporter, wd)
    try:
        return _transcribe_video(video, cfg, rep, cancel, wd,
                                 _stages or StageCounter(rep, job_stage_names(cfg)))
    finally:
        if own:
            rep.close()  # type: ignore[attr-defined]


def _transcribe_video(video, cfg, rep, cancel, wd, stages) -> Transcript:
    from .segment import build_sentences, sanitize_words
    p = Path(video)
    if not p.is_file():
        raise FileNotFoundError(f"The file '{video}' does not exist (was it moved or renamed?).")
    audio.ffmpeg_path()
    keys = cache_keys(video, cfg)
    cached = _load_cached_transcript(wd, keys, rep)
    if cached is not None:
        for name in TRANSCRIBE_STAGES:
            stages.next(name)
        rep.log(f"Using the saved transcript ({len(cached.sentences)} sentences). Delete "
                f"{wd / 'transcript.json'} to transcribe again.")
        rep.progress(1.0, "")
        return cached

    tcfg = cfg.transcription
    # ---------------------------------------------------------------- 1. audio + 2. Whisper
    raw = _load_keyed(wd / "words.json", keys["whisper"])
    stages.next("Preparing audio")
    if raw is None:
        wav = wd / "audio.wav"
        rep.log(f"Extracting audio from {p.name}" + (" (with clean-up)" if tcfg.audio_cleanup else ""))
        audio.extract_audio(video, str(wav), tcfg.audio_cleanup, cancel, rep)
        cancel.raise_if_cancelled()
        stages.next("Transcribing")
        t0 = time.monotonic()
        raw = _run_transcription(str(wav), cfg, rep, cancel, wd)
        rep.log(f"Transcribed {len(raw.get('words', []))} words in {time.monotonic() - t0:.0f} s "
                f"({raw.get('device', '?')}, {raw.get('compute_type', '?')}).")
        _save_keyed(wd / "words.json", keys["whisper"], raw)
        try:
            wav.unlink()
        except OSError:
            pass
    else:
        rep.log("Using the saved Whisper result.")
        stages.next("Transcribing")
        rep.progress(1.0, "")
    cancel.raise_if_cancelled()

    language = (tcfg.language if tcfg.language and tcfg.language != "auto" else raw.get("language")) or "en"
    words = sanitize_words([Word.from_dict(w) for w in raw.get("words", [])])
    if not words:
        rep.log(f"No speech was detected in '{p.name}'.", "warning")

    # ---------------------------------------------------------------- 3. punctuation
    stages.next("Restoring punctuation")
    words = _restore_punctuation(words, cfg, language, rep, cancel, wd, keys)
    cancel.raise_if_cancelled()

    # ---------------------------------------------------------------- 4. sentences
    stages.next("Building sentences")
    sentences = build_sentences(words, cfg.segmentation, language)
    duration = float(raw.get("duration") or 0.0)
    if duration <= 0:
        try:
            duration = float(audio.probe(video).get("duration") or 0.0)
        except Exception:
            duration = words[-1].end if words else 0.0
    transcript = Transcript(language=language, duration=duration, sentences=sentences,
                            model=str(raw.get("model", tcfg.model)), source_path=str(p.resolve()),
                            language_probability=float(raw.get("language_probability", 1.0) or 1.0))
    save_transcript(video, cfg, transcript)
    rep.log(f"{len(sentences)} sentences in {languages.name(language)}.")
    rep.progress(1.0, "")
    return transcript


def _restore_punctuation(words: list[Word], cfg: JobConfig, language: str, rep: Reporter,
                         cancel: CancelToken, wd: Path, keys: dict) -> list[Word]:
    from . import punctuate
    tcfg = cfg.transcription
    mode = (tcfg.punctuation or "auto").lower()
    if mode == "off" or not words:
        rep.log("Punctuation restoration is off." if mode == "off" else "Nothing to punctuate.")
        return words
    cached = _load_keyed(wd / "words.punct.json", keys["punct"])
    if cached is not None:
        rep.log("Using the saved punctuation result.")
        return [Word.from_dict(w) for w in cached]
    use_model = mode == "always" or punctuate.needs_restoration(words)
    if not use_model:
        rep.log("Punctuation from Whisper looks fine; no restoration needed.")
        out = words
    else:
        supports = getattr(punctuate, "model_supports", lambda _l: True)
        if supports(language):
            try:
                out = run_in_subprocess(_punctuate_entry(), (words, tcfg, language), rep, cancel,
                                        "Punctuation", log_path=str(wd / "worker.log"))
            except WorkerError as e:
                rep.log(f"Punctuation model failed ({e}); using the pause-based heuristic.", "warning")
                out = punctuate.heuristic_restore(words, language)
        else:
            out = punctuate.restore(words, tcfg, language, rep)   # pure heuristic path, no model
    _save_keyed(wd / "words.punct.json", keys["punct"], [w.to_dict() for w in out])
    return out


# ============================================================================ outputs
class _SliceReporter(Reporter):
    def __init__(self, inner: Reporter, index: int, total: int) -> None:
        self.inner, self.index, self.total = inner, index, max(1, total)

    def stage(self, name, index, total):
        self.inner.stage(name, index, total)

    def progress(self, fraction, message=""):
        self.inner.progress((self.index + max(0.0, min(1.0, fraction))) / self.total, message)

    def log(self, message, level="info"):
        self.inner.log(message, level)


def _translate(sentences: list[Sentence], src: str, targets: list[str], cfg: JobConfig, rep: Reporter,
               cancel: CancelToken, wd: Path) -> dict[str, dict[int, list[str]]]:
    from ..translate import backend_needs_subprocess, items_to_dicts, translate_languages
    items = [TranslationItem(sentence_id=s.id, chunks=[c.text for c in s.chunks]) for s in sentences
             if s.chunks]
    tcfg = dataclasses.replace(cfg.translation, target_languages=list(targets))
    if not items:
        return {t: {} for t in targets}
    rep.log(f"Translating {len(items)} sentences with {tcfg.backend}"
            + (f" ({tcfg.model})" if tcfg.model else "") + f" into {len(targets)} language(s).")
    if backend_needs_subprocess(tcfg.backend):
        try:
            return run_in_subprocess(_translate_entry(), (items_to_dicts(items), src,
                                                         dataclasses.asdict(tcfg), str(wd)),
                                     rep, cancel, "Translation", log_path=str(wd / "worker.log"))
        except WorkerError as e:
            if e.is_oom:
                raise WorkerError(f"{e.message}\nOut of memory while translating. Finished batches are "
                                  "saved; choose a smaller model or batch size and run again to resume.",
                                  e.traceback_text, True, e.exitcode, e.crashed) from None
            raise
    translator = _get_translator(tcfg, rep)
    translator.load()
    try:
        return translate_languages(translator, items, src, targets, str(wd), rep, cancel)
    finally:
        try:
            translator.unload()
        except Exception:
            pass


def _complete_texts(sentences: list[Sentence], texts: dict, lang: str, rep: Reporter) -> dict[int, list[str]]:
    """Make sure every sentence has one text per chunk (keys may be str after JSON round trips)."""
    norm: dict[int, list[str]] = {}
    for k, v in (texts or {}).items():
        try:
            norm[int(k)] = list(v)
        except (TypeError, ValueError):
            continue
    missing = 0
    for s in sentences:
        n = len(s.chunks)
        v = norm.get(s.id)
        if v is None or len(v) != n:
            missing += 1
            norm[s.id] = [c.text for c in s.chunks] if v is None else (v + [""] * n)[:n]
    if missing:
        rep.log(f"{missing} sentence(s) had no {languages.name(lang)} translation; the original text "
                "is used there.", "warning")
    return norm


def _stem(video: str) -> str:
    return Path(video).stem


def produce_outputs(video: str, transcript: Transcript, cfg: JobConfig, reporter: Reporter,
                    cancel: CancelToken, _stages: StageCounter | None = None) -> JobResult:
    """plan chunks -> translate (one subprocess for local backends) -> cues -> files -> burn/embed."""
    video = str(video)
    cancel = cancel or CancelToken()
    out_dir = _out_dir(video, cfg)
    wd = work_dir(out_dir)
    wd.mkdir(parents=True, exist_ok=True)
    rep, own = _with_log(reporter, wd)
    try:
        if _stages is None:
            _stages = StageCounter(rep, job_stage_names(cfg))
            _stages.i = len(TRANSCRIBE_STAGES)
        return _produce_outputs(video, transcript, cfg, rep, cancel, out_dir, wd, _stages)
    finally:
        if own:
            rep.close()  # type: ignore[attr-defined]


def _produce_outputs(video, transcript, cfg, rep, cancel, out_dir: Path, wd: Path, stages) -> JobResult:
    from .segment import plan_all
    from .timing import build_cues
    from . import writers
    result = JobResult(video=video, output_dir=str(out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    src = transcript.language or "en"
    stem = _stem(video)
    o = cfg.output

    if any(s.edited for s in transcript.sentences) or _sentence_count_changed(wd, transcript):
        try:
            save_transcript(video, cfg, transcript)   # keep the user's edits (and deletions)
        except OSError:
            pass
    tpath = wd / "transcript.json"
    result.transcript_path = str(tpath) if tpath.exists() else ""

    sentences = [s for s in transcript.sentences if (s.text or "").strip() or s.words]
    plan_all(sentences, cfg.segmentation, src)
    if not sentences:
        result.warnings.append("No speech was detected, so the subtitles are empty.")

    targets = _targets(cfg, src, rep)
    texts_by_lang: dict[str, dict[int, list[str]]] = {}
    if targets:
        stages.next("Translating")
        raw = _translate(sentences, src, targets, cfg, rep, cancel, wd)
        for t in targets:
            texts_by_lang[t] = _complete_texts(sentences, raw.get(t, {}), t, rep)
    elif "Translating" in stages.names:
        stages.next("Translating")
        rep.log("No translation needed.")
    cancel.raise_if_cancelled()

    # ---------------------------------------------------------------- write subtitle files
    stages.next("Writing subtitles")
    info: dict = {"width": 1920, "height": 1080, "has_video": False}
    try:
        info = audio.probe(video)
    except Exception as e:
        rep.log(f"Could not read the video size ({e}); assuming 1920x1080.", "warning")
    width, height = info.get("width") or 1920, info.get("height") or 1080
    seg = cfg.segmentation
    cues_by_lang: dict[str, list] = {}
    src_cues = build_cues(sentences, None, seg, src)
    cues_by_lang[src] = src_cues
    for t in targets:
        cues_by_lang[t] = build_cues(sentences, texts_by_lang[t], seg, t)

    write_source = o.include_source or not targets
    file_langs = ([src] if write_source else []) + targets
    srt_paths: dict[str, str] = {}

    def rtl(lang: str) -> bool:
        return bool(o.rtl_marks and languages.is_rtl(lang))

    for lang in file_langs:
        cues = cues_by_lang[lang]
        base = out_dir / f"{stem}.{lang}"
        if o.write_srt:
            pth = str(base) + ".srt"
            writers.write_srt(cues, pth, rtl=rtl(lang))
            srt_paths[lang] = pth
            result.files.append(pth)
        if o.write_vtt:
            pth = str(base) + ".vtt"
            writers.write_vtt(cues, pth, rtl=rtl(lang))
            result.files.append(pth)
        if o.write_ass:
            pth = str(base) + ".ass"
            _write_ass(writers, cues, pth, cfg, width, height, lang, src, src_cues)
            result.files.append(pth)
        rep.log(f"Wrote {len(cues)} {languages.name(lang)} subtitles.")
    try:
        writers.write_json(src_cues, str(wd / f"cues.{src}.json"))
        for t in targets:
            writers.write_json(cues_by_lang[t], str(wd / f"cues.{t}.json"))
    except Exception:
        pass
    rep.progress(1.0, "")

    # ---------------------------------------------------------------- burn
    from . import video as video_mod
    if o.burn:
        stages.next("Burning subtitles")
        cancel.raise_if_cancelled()
        if not info.get("has_video"):
            msg = f"'{Path(video).name}' has no video picture; burn-in skipped."
            rep.log(msg, "warning")
            result.warnings.append(msg)
        else:
            wanted = o.burn_languages or [targets[0] if targets else "src"]
            langs: list[str] = []
            for code in wanted:
                lang = src if code.lower() in _SOURCE_ALIASES else code
                if lang not in cues_by_lang:
                    msg = f"Cannot burn {languages.name(lang)}: it is not one of this job's languages."
                    rep.log(msg, "warning")
                    result.warnings.append(msg)
                elif lang not in langs:
                    langs.append(lang)
            for i, lang in enumerate(langs):
                ass = wd / f"burn.{lang}.ass"
                _write_ass(writers, cues_by_lang[lang], str(ass), cfg, width, height, lang, src, src_cues)
                out = out_dir / f"{stem}.{lang}.burned.mp4"
                rep.log(f"Burning {languages.name(lang)} subtitles into {out.name}")
                path = video_mod.burn(video, str(ass), str(out), cfg.style, o, _SliceReporter(rep, i, len(langs)),
                                      cancel, lang=lang)
                if path:
                    result.files.append(path)

    # ---------------------------------------------------------------- embed
    if o.embed:
        stages.next("Embedding subtitles")
        cancel.raise_if_cancelled()
        if not info.get("has_video"):
            msg = f"'{Path(video).name}' has no video picture; embedded subtitles skipped."
            rep.log(msg, "warning")
            result.warnings.append(msg)
        else:
            order = targets + [src]
            tracks = []
            for i, lang in enumerate(order):
                pth = srt_paths.get(lang)
                if not pth:
                    pth = str(wd / "embed" / f"{stem}.{lang}.srt")
                    writers.write_srt(cues_by_lang[lang], pth, rtl=rtl(lang))
                tracks.append((pth, lang, i == 0))
            container = (o.embed_container or "mkv").lower()
            out = out_dir / f"{stem}.subtitled.{container}"
            rep.log(f"Embedding {len(tracks)} subtitle track(s) into {out.name}")
            path = video_mod.embed(video, tracks, str(out), container, rep, cancel)
            if path:
                result.files.append(path)

    rep.log(f"Done: {len(result.files)} file(s) in {out_dir}")
    return result


def _sentence_count_changed(wd: Path, transcript: Transcript) -> bool:
    """True if the saved transcript has a different number of sentences (the user deleted lines
    in the review dialog without editing any other line)."""
    try:
        saved = json.loads((wd / "transcript.json").read_text(encoding="utf-8"))
        return len(saved.get("sentences", [])) != len(transcript.sentences)
    except (OSError, ValueError, AttributeError):
        return False


def _write_ass(writers, cues, path, cfg: JobConfig, width, height, lang, src, src_cues) -> None:
    o = cfg.output
    rtl = bool(o.rtl_marks and languages.is_rtl(lang))
    if cfg.style.bilingual and lang != src:
        writers.write_ass(cues, path, cfg.style, width, height, rtl=rtl, secondary=src_cues,
                          secondary_rtl=bool(o.rtl_marks and languages.is_rtl(src)))
    else:
        writers.write_ass(cues, path, cfg.style, width, height, rtl=rtl)


# ============================================================================ whole job
def run_job(video: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken) -> JobResult:
    """Validate, transcribe, produce outputs. Errors become JobResult(success=False);
    Cancelled is re-raised."""
    video = str(video)
    cancel = cancel or CancelToken()
    out_dir = _out_dir(video, cfg)
    wd = work_dir(out_dir)
    try:
        wd.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return JobResult(video=video, output_dir=str(out_dir), success=False,
                         error=f"Cannot create the output folder '{out_dir}': {e}")
    rep = JobLogReporter(reporter, wd / "job.log")
    rep.write_raw(f"---- Lisan job: {video}")
    result: JobResult | None = None
    try:
        warnings = validate(video, cfg)
        for w in warnings:
            rep.log(w, "warning")
        stages = StageCounter(rep, job_stage_names(cfg))
        transcript = transcribe_video(video, cfg, rep, cancel, _stages=stages)
        result = produce_outputs(video, transcript, cfg, rep, cancel, _stages=stages)
        result.warnings = warnings + result.warnings
    except Cancelled:
        rep.log("Cancelled.", "warning")
        raise
    except Exception as e:  # noqa: BLE001
        msg = getattr(e, "message", None) or str(e) or type(e).__name__
        rep.log(f"Job failed: {msg}", "error")
        rep.write_raw(traceback.format_exc() + (getattr(e, "traceback_text", "") or ""))
        result = JobResult(video=video, output_dir=str(out_dir), success=False, error=msg)
    finally:
        if (cfg.translation.backend or "") == "ollama":
            try:
                from ..translate.ollama import unload_model
                unload_model(cfg.translation.base_url, cfg.translation.model)
            except Exception:
                pass
        rep.close()
    if not cfg.output.keep_work_files and result.success:
        shutil.rmtree(wd, ignore_errors=True)
        result.transcript_path = ""
    return result


# ============================================================================ re-burn an SRT
def _lang_from_filename(path: str) -> str | None:
    parts = Path(path).name.split(".")[1:-1]     # "My Video.ar.edited.srt" -> ["ar", "edited"]
    for part in reversed(parts):
        L = languages.get(part)
        if L.code in languages.BY_CODE:
            return L.code
    return None


def burn_existing(video: str, srt_path: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken,
                  lang: str | None = None) -> str:
    """Burn an (edited) SRT into the video with the job's style. Returns the output path."""
    from . import video as video_mod
    from .writers import read_srt, write_ass
    reporter = reporter or NullReporter()
    video = str(video)
    if not Path(video).is_file():
        raise FileNotFoundError(f"The file '{video}' does not exist.")
    if not Path(srt_path).is_file():
        raise FileNotFoundError(f"The subtitle file '{srt_path}' does not exist.")
    audio.ffmpeg_path()
    lang = lang or _lang_from_filename(srt_path) or (cfg.translation.target_languages or ["en"])[0]
    reporter.stage("Burning subtitles", 1, 1)
    cues = read_srt(srt_path)
    if not cues:
        raise ValueError(f"No subtitles found in '{Path(srt_path).name}'. Is it a valid .srt file?")
    info = audio.probe(video)
    if not info.get("has_video"):
        raise ValueError(f"'{Path(video).name}' has no video picture to burn subtitles into.")
    out_dir = _out_dir(video, cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{_stem(video)}.{lang}.burned.mp4"
    tmp = Path(tempfile.mkdtemp(prefix="lisan-reburn-"))
    try:
        ass = tmp / "subs.ass"
        write_ass(cues, str(ass), cfg.style, info.get("width") or 1920, info.get("height") or 1080,
                  rtl=bool(cfg.output.rtl_marks and languages.is_rtl(lang)))
        reporter.log(f"Burning {len(cues)} {languages.name(lang)} subtitles into {out.name}")
        path = video_mod.burn(video, str(ass), str(out), cfg.style, cfg.output, reporter, cancel, lang=lang)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not path:
        raise ValueError("Burn-in was skipped (no video picture).")
    reporter.log(f"Saved {path}")
    return path


# ============================================================================ editable transcript
_TXT_LINE = re.compile(r"^\s*(\d+:\d{1,2}:\d{1,2}[,.]\d{1,3})\s*-->\s*(\d+:\d{1,2}:\d{1,2}[,.]\d{1,3})\s*\|\s?(.*?)\s*$")


def _ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _parse_ts(s: str) -> float:
    h, m, rest = s.split(":")
    sec, ms = re.split(r"[,.]", rest)
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms.ljust(3, "0")[:3]) / 1000.0


def export_transcript_txt(transcript: Transcript, path: str | Path) -> str:
    """Write the editable "HH:MM:SS,mmm --> HH:MM:SS,mmm | text" file (one sentence per line)."""
    lines = [
        "# Lisan transcript. Fix any mistakes in the text after the '|'. Keep the times as they are",
        "# (or adjust them carefully). Delete the text of a line to remove it. Lines starting with #",
        f"# are ignored. Language: {transcript.language}",
    ]
    for s in transcript.sentences:
        text = " ".join((s.text or "").split())
        if text:
            lines.append(f"{_ts(s.start)} --> {_ts(s.end)} | {text}")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(p)


def _norm_text(s: str) -> str:
    return " ".join(s.split()).lower()


def import_transcript_txt(path: str | Path, transcript: Transcript) -> Transcript:
    """Read an edited transcript .txt. Unchanged lines keep their sentence (and exact word timings);
    changed lines are re-timed with segment.retime_edited_sentence."""
    from .segment import retime_edited_sentence
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    originals = list(transcript.sentences)
    all_words = [w for s in originals for w in s.words]
    by_time = {(round(s.start, 3), round(s.end, 3)): s for s in originals}
    out: list[Sentence] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _TXT_LINE.match(line)
        if not m:
            continue
        start, end, new_text = _parse_ts(m.group(1)), _parse_ts(m.group(2)), m.group(3).strip()
        if not new_text:
            continue
        if end < start:
            start, end = end, start
        orig = by_time.get((round(start, 3), round(end, 3)))
        if orig is None:
            for s in originals:
                if abs(s.start - start) < 0.0015 and abs(s.end - end) < 0.0015:
                    orig = s
                    break
        sid = len(out)
        if orig is not None and _norm_text(orig.text) == _norm_text(new_text):
            s2 = copy.deepcopy(orig)
            s2.id, s2.chunks = sid, []
            out.append(s2)
            continue
        if orig is not None:
            base_words = orig.words
        else:
            base_words = [w for w in all_words if start - 0.05 <= (w.start + w.end) / 2 <= end + 0.05]
        words = retime_edited_sentence(list(base_words), new_text, start, end)
        if not words:
            continue
        out.append(Sentence(id=sid, start=start, end=end, text=" ".join(new_text.split()), words=words,
                            chunks=[], edited=True))
    return Transcript(language=transcript.language, duration=transcript.duration, sentences=out,
                      model=transcript.model, source_path=transcript.source_path,
                      language_probability=transcript.language_probability)


def import_transcript_json(path: str | Path) -> Transcript:
    """Read a hand-edited ``transcript.json``. A sentence whose "text" no longer matches its words
    is re-timed with segment.retime_edited_sentence (so the edit reaches the subtitles) and marked
    edited; a sentence whose text was emptied is dropped."""
    from .segment import retime_edited_sentence
    t = Transcript.load(path)
    keep: list[Sentence] = []
    for s in t.sentences:
        text = " ".join((s.text or "").split())
        if not text:
            continue
        # compare without spaces: Chinese/Japanese sentence text is joined without them
        if "".join(text.split()) != "".join("".join(w.text for w in s.words).split()):
            words = retime_edited_sentence(list(s.words), text, s.start, s.end)
            if not words:
                continue
            s.words, s.text, s.edited, s.chunks = words, text, True, []
        keep.append(s)
    t.sentences = keep
    return t
