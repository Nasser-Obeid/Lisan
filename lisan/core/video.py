"""Burn subtitles into the picture (re-encode) or embed them as selectable tracks (no re-encode).

Burning runs ffmpeg with cwd set to a temp folder that holds ``subs.ass`` and ``fonts/``, so
the filter is just ``ass=subs.ass:fontsdir=fonts`` and no Windows path escaping is needed.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterable

from .. import languages
from ..config import OutputConfig, StyleConfig
from ..progress import Cancelled, CancelToken, NullReporter, Reporter
from . import audio
from .audio import probe, run_ffmpeg

MP4_AUDIO_OK = {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac", "mp2"}
FONT_EXTS = {".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2"}


def _is_mp4(path: str | Path) -> bool:
    return Path(path).suffix.lower() in (".mp4", ".m4v", ".mov")


def _encoder_args(name: str, cfg: OutputConfig) -> list[str]:
    crf = int(cfg.quality_crf)
    if name in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
        return ["-c:v", name, "-preset", "p5", "-rc", "vbr", "-cq", str(crf + 1), "-b:v", "0"]
    if name in ("h264_videotoolbox", "hevc_videotoolbox"):
        q = int(max(30, min(90, 99 - crf * 1.9)))     # crf 18 -> ~65
        return ["-c:v", name, "-q:v", str(q)]
    if name in ("h264_qsv", "hevc_qsv"):
        return ["-c:v", name, "-global_quality", str(crf), "-preset", "medium"]
    if name in ("h264_amf", "hevc_amf"):
        return ["-c:v", name, "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf + 2)]
    if name in ("libx265",):
        return ["-c:v", name, "-crf", str(crf + 4), "-preset", cfg.encoder_preset or "medium"]
    return ["-c:v", "libx264", "-crf", str(crf), "-preset", cfg.encoder_preset or "medium"]


def choose_encoders(cfg: OutputConfig) -> list[str]:
    """Ordered encoder attempts; libx264 is always the last resort."""
    avail = audio.encoders()
    want = (cfg.video_encoder or "auto").strip()
    order: list[str] = []
    if want == "auto":
        if "h264_nvenc" in avail:
            try:
                from .gpu import detect_devices
                if detect_devices()["cuda"]:
                    order.append("h264_nvenc")
            except Exception:
                pass
        if sys.platform == "darwin" and "h264_videotoolbox" in avail:
            order.append("h264_videotoolbox")
    elif want != "libx264":
        order.append(want)
    order.append("libx264")
    return order


def _prepare_fonts(dst: Path, style: StyleConfig, fonts_dir: str | None) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    if style.font_file and os.path.isfile(style.font_file):
        try:
            shutil.copy2(style.font_file, dst / Path(style.font_file).name)
        except OSError:
            pass
    if fonts_dir and os.path.isdir(fonts_dir):
        for f in Path(fonts_dir).iterdir():
            if f.suffix.lower() in FONT_EXTS and f.is_file():
                try:
                    shutil.copy2(f, dst / f.name)
                except OSError:
                    pass


def _partial_path(out: Path) -> Path:
    return out.with_name(out.stem + ".partial" + out.suffix)


def _audio_modes(info: dict, out_path: Path) -> list[str]:
    if not info.get("has_audio"):
        return ["none"]
    codec = (info.get("audio_codec") or "").lower()
    if _is_mp4(out_path) and codec and codec not in MP4_AUDIO_OK:
        return ["aac"]
    return ["copy", "aac"]


def _audio_args(mode: str) -> list[str]:
    if mode == "copy":
        return ["-c:a", "copy"]
    if mode == "aac":
        return ["-c:a", "aac", "-b:a", "192k"]
    return []


def burn(video: str, ass_path_or_cues, out_path: str, style: StyleConfig, cfg: OutputConfig,
         reporter: Reporter | None, cancel: CancelToken | None, fonts_dir: str | None = None,
         lang: str = "") -> str:
    """Hard-burn subtitles. ``ass_path_or_cues`` is a .ass file or a list of Cue.

    Returns the output path, or "" if skipped (audio-only input).
    """
    reporter = reporter or NullReporter()
    info = probe(video)
    if not info.get("has_video"):
        reporter.log(f"'{Path(video).name}' has no video picture; skipping burn-in.", "warning")
        return ""
    from .audio import LIBASS_MISSING_MSG, has_libass
    if not has_libass():
        raise RuntimeError(LIBASS_MISSING_MSG)
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="lisan-burn-"))
    partial = _partial_path(out)
    try:
        ass = tmp / "subs.ass"
        if isinstance(ass_path_or_cues, (str, os.PathLike)):
            shutil.copyfile(ass_path_or_cues, ass)
        else:
            from .writers import write_ass
            rtl = bool(cfg.rtl_marks and lang and languages.is_rtl(lang))
            write_ass(list(ass_path_or_cues), str(ass), style, info["width"] or 1920,
                      info["height"] or 1080, rtl=rtl)
        _prepare_fonts(tmp / "fonts", style, fonts_dir)
        src = str(Path(video).resolve())
        base = ["-y", "-i", src, "-map", "0:V:0", "-map", "0:a?", "-vf", "ass=subs.ass:fontsdir=fonts",
                "-pix_fmt", "yuv420p"]
        tail = ["-map_metadata", "0", "-sn"]
        if _is_mp4(out):
            tail += ["-movflags", "+faststart"]
        last_err: str = ""
        encs = choose_encoders(cfg)
        for ei, enc in enumerate(encs):
            for am in _audio_modes(info, out):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                args = base + _encoder_args(enc, cfg) + _audio_args(am) + tail + [str(partial)]
                try:
                    reporter.log(f"Encoding with {enc}" + (" (audio re-encoded to AAC)" if am == "aac" else ""))
                    run_ffmpeg(args, reporter, cancel, duration=info["duration"] or None, cwd=str(tmp))
                    os.replace(partial, out)
                    return str(out)
                except Cancelled:
                    raise
                except RuntimeError as e:
                    last_err = str(e)
                    low = last_err.lower()
                    audio_problem = am == "copy" and any(k in low for k in (
                        "audio", "codec not currently supported", "could not find tag",
                        "could not write header", "invalid argument"))
                    if audio_problem:
                        reporter.log("Copying the audio failed for this container; re-encoding it to AAC.",
                                     "warning")
                        continue
                    break
            if ei + 1 < len(encs):
                reporter.log(f"Encoder {enc} failed ({last_err.splitlines()[-1][:160] if last_err else ''}); "
                             f"retrying with {encs[ei + 1]}.", "warning")
        raise RuntimeError(f"Burning subtitles failed. {last_err}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            if partial.exists():
                partial.unlink()
        except OSError:
            pass


def embed(video: str, tracks: Iterable[tuple[str, str, bool]], out_path: str, container: str,
          reporter: Reporter | None, cancel: CancelToken | None) -> str:
    """Mux SRT files as selectable subtitle tracks without re-encoding.

    ``tracks`` = [(srt_path, lang_code, is_default)]. Returns the output path, or "" if skipped.
    """
    reporter = reporter or NullReporter()
    tracks = list(tracks)
    info = probe(video)
    if not info.get("has_video"):
        reporter.log(f"'{Path(video).name}' has no video picture; skipping embedded subtitles.", "warning")
        return ""
    if not tracks:
        reporter.log("No subtitle tracks to embed.", "warning")
        return ""
    container = (container or "mkv").lower().lstrip(".")
    out = Path(out_path).resolve()
    if out.suffix.lower().lstrip(".") != container:
        out = out.with_suffix("." + container)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = _partial_path(out)
    sub_codec = "mov_text" if container in ("mp4", "m4v", "mov") else "srt"
    if tracks and not any(t[2] for t in tracks):
        tracks[0] = (tracks[0][0], tracks[0][1], True)
    seen_default = False

    args = ["-y", "-i", str(Path(video).resolve())]
    for srt, _lang, _d in tracks:
        args += ["-f", "srt", "-i", str(Path(srt).resolve())]
    args += ["-map", "0:V", "-map", "0:a?"]   # V: real video, not cover art
    for i in range(len(tracks)):
        args += ["-map", f"{i + 1}:0"]
    args += ["-c:v", "copy"]
    meta: list[str] = []
    for i, (_srt, lang, is_default) in enumerate(tracks):
        L = languages.get(lang)
        meta += [f"-metadata:s:s:{i}", f"language={L.iso639_2}", f"-metadata:s:s:{i}", f"title={L.name}"]
        default = bool(is_default) and not seen_default
        seen_default = seen_default or default
        meta += [f"-disposition:s:{i}", "default" if default else "0"]
    tail = ["-c:s", sub_codec] + meta + ["-map_metadata", "0"]
    if container in ("mp4", "m4v", "mov"):
        tail += ["-movflags", "+faststart"]
    last_err = ""
    try:
        for am in _audio_modes(info, out):
            if cancel is not None:
                cancel.raise_if_cancelled()
            try:
                run_ffmpeg(args + _audio_args(am) + tail + [str(partial)], reporter, cancel,
                           duration=info["duration"] or None)
                os.replace(partial, out)
                return str(out)
            except Cancelled:
                raise
            except RuntimeError as e:
                last_err = str(e)
                if am == "copy":
                    reporter.log("Copying the audio into this container failed; re-encoding it to AAC.",
                                 "warning")
                    continue
                break
        hint = " Try the MKV container, which accepts every codec." if sub_codec == "mov_text" else ""
        raise RuntimeError(f"Embedding subtitles failed.{hint} {last_err}")
    finally:
        try:
            if partial.exists():
                partial.unlink()
        except OSError:
            pass
