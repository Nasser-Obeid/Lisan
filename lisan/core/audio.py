"""ffmpeg/ffprobe discovery, media probing, audio extraction, frame grabs and a cancellable runner."""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

from ..progress import Cancelled, CancelToken, NullReporter, Reporter
from .gpu import no_window_kwargs

_EXE = ".exe" if sys.platform == "win32" else ""
REPO_ROOT = Path(__file__).resolve().parents[2]


class FFmpegNotFoundError(RuntimeError, FileNotFoundError):
    pass


class NoAudioError(RuntimeError):
    pass


FFMPEG_MISSING_MSG = ("ffmpeg was not found. Install it (Windows: run scripts/setup or "
                      "'winget install Gyan.FFmpeg'; macOS: 'brew install ffmpeg-full'; Linux: "
                      "'sudo apt install ffmpeg'), or put ffmpeg in <Lisan folder>/tools/ffmpeg/bin.")


def _bundled_dirs() -> list[Path]:
    roots = [REPO_ROOT]
    if getattr(sys, "frozen", False):
        roots.insert(0, Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.insert(0, Path(meipass))
    dirs = []
    for r in roots:
        dirs += [r / "tools" / "ffmpeg" / "bin", r / "tools" / "ffmpeg"]
    return dirs


#: Homebrew's regular "ffmpeg" formula was slimmed down in January 2026 and no longer includes
#: libass, which burning subtitles needs. "ffmpeg-full" has it but is keg-only (not on PATH),
#: so on macOS we look there first.
_MAC_FULL_DIRS = [Path("/opt/homebrew/opt/ffmpeg-full/bin"), Path("/usr/local/opt/ffmpeg-full/bin")]


@lru_cache(maxsize=None)
def _find(name: str) -> str | None:
    if sys.platform == "darwin":
        for d in _MAC_FULL_DIRS:
            cand = d / name
            if cand.is_file():
                return str(cand)
    p = shutil.which(name)
    if p:
        return p
    for d in _bundled_dirs():
        cand = d / (name + _EXE)
        if cand.is_file():
            return str(cand)
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg  # type: ignore
            exe = imageio_ffmpeg.get_ffmpeg_exe()
            if exe and os.path.isfile(exe):
                return exe
        except Exception:
            pass
    elif name == "ffprobe":
        # ffprobe usually sits next to ffmpeg
        ff = _find("ffmpeg")
        if ff:
            cand = Path(ff).with_name("ffprobe" + _EXE)
            if cand.is_file():
                return str(cand)
    return None


def find_ffmpeg() -> str | None:
    return _find("ffmpeg")


def ffmpeg_path() -> str:
    """Path to ffmpeg (PATH, then <repo>/tools/ffmpeg/bin, then imageio-ffmpeg). Raises if missing."""
    p = _find("ffmpeg")
    if not p:
        raise FFmpegNotFoundError(FFMPEG_MISSING_MSG)
    return p


def ffprobe_path() -> str:
    """Path to ffprobe, or "" if it is not installed (probe() then parses ``ffmpeg -i``)."""
    return _find("ffprobe") or ""


def clear_cache() -> None:
    _find.cache_clear()
    encoders.cache_clear()
    filters.cache_clear()


def ffmpeg_version(exe: str | None = None) -> str:
    exe = exe or find_ffmpeg()
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, text=True,
                           timeout=15, encoding="utf-8", errors="replace", **no_window_kwargs())
        first = (r.stdout or "").splitlines()[:1]
        m = re.search(r"version\s+(\S+)", first[0]) if first else None
        return m.group(1) if m else (first[0] if first else "")
    except (OSError, subprocess.SubprocessError):
        return ""


def _list(kind: str) -> frozenset[str]:
    exe = find_ffmpeg()
    if not exe:
        return frozenset()
    try:
        r = subprocess.run([exe, "-hide_banner", f"-{kind}"], capture_output=True, text=True,
                           timeout=20, encoding="utf-8", errors="replace", **no_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    names = set()
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[A-Z.|\-]{2,8}", parts[0]) and parts[1] != "=":
            names.add(parts[1])
    return frozenset(names)


@lru_cache(maxsize=None)
def encoders() -> frozenset[str]:
    """Names listed by ``ffmpeg -encoders``."""
    return _list("encoders")


@lru_cache(maxsize=None)
def filters() -> frozenset[str]:
    return _list("filters")


def has_libass() -> bool:
    return "ass" in filters() or "subtitles" in filters()


# ----------------------------------------------------------------------------- probe
def _parse_rate(s: str | None) -> float:
    if not s or s in ("0/0", "N/A"):
        return 0.0
    try:
        if "/" in s:
            a, b = s.split("/", 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(s)
    except ValueError:
        return 0.0


def _empty_info() -> dict:
    return {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0, "has_audio": False,
            "audio_streams": 0, "video_codec": "", "has_video": False, "audio_codec": ""}


def _probe_ffprobe(exe: str, video: str) -> dict:
    r = subprocess.run([exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", video],
                       capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
                       **no_window_kwargs())
    if r.returncode != 0:
        raise RuntimeError(f"Could not read media file {video}: {(r.stderr or '').strip()[-400:]}")
    data = json.loads(r.stdout or "{}")
    info = _empty_info()
    durations: list[float] = []
    fmt = data.get("format") or {}
    fmt_duration = 0.0
    try:
        if fmt.get("duration") not in (None, "N/A"):
            fmt_duration = float(fmt["duration"])
    except ValueError:
        pass
    for s in data.get("streams") or []:
        ctype = s.get("codec_type")
        try:
            if s.get("duration") not in (None, "N/A"):
                durations.append(float(s["duration"]))
        except ValueError:
            pass
        if ctype == "video":
            if (s.get("disposition") or {}).get("attached_pic"):
                continue   # cover art in audio files is not a video
            if not info["has_video"]:
                info["has_video"] = True
                info["width"] = int(s.get("width") or 0)
                info["height"] = int(s.get("height") or 0)
                info["fps"] = _parse_rate(s.get("avg_frame_rate")) or _parse_rate(s.get("r_frame_rate"))
                info["video_codec"] = s.get("codec_name") or ""
        elif ctype == "audio":
            info["audio_streams"] += 1
            if not info["audio_codec"]:
                info["audio_codec"] = s.get("codec_name") or ""
    info["has_audio"] = info["audio_streams"] > 0
    info["duration"] = fmt_duration or (max(durations) if durations else 0.0)
    return info


def _probe_ffmpeg(exe: str, video: str) -> dict:
    r = subprocess.run([exe, "-hide_banner", "-i", video], capture_output=True, text=True, timeout=60,
                       encoding="utf-8", errors="replace", **no_window_kwargs())
    err = r.stderr or ""
    if "Input #" not in err:
        raise RuntimeError(f"Could not read media file {video}: {err.strip()[-400:]}")
    info = _empty_info()
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for line in err.splitlines():
        line = line.strip()
        if not line.startswith("Stream #"):
            continue
        if ": Video:" in line:
            if "attached pic" in line:
                continue
            if not info["has_video"]:
                info["has_video"] = True
                cm = re.search(r"Video:\s*([A-Za-z0-9_]+)", line)
                info["video_codec"] = cm.group(1) if cm else ""
                sm = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
                if sm:
                    info["width"], info["height"] = int(sm.group(1)), int(sm.group(2))
                fm = re.search(r"([\d.]+)\s*fps", line) or re.search(r"([\d.]+)\s*tbr", line)
                if fm:
                    info["fps"] = float(fm.group(1))
        elif ": Audio:" in line:
            info["audio_streams"] += 1
            if not info["audio_codec"]:
                cm = re.search(r"Audio:\s*([A-Za-z0-9_]+)", line)
                info["audio_codec"] = cm.group(1) if cm else ""
    info["has_audio"] = info["audio_streams"] > 0
    return info


def probe(video: str) -> dict:
    """{"duration", "width", "height", "fps", "has_audio", "audio_streams", "video_codec",
    "has_video", "audio_codec"}. Uses ffprobe, or parses ``ffmpeg -i`` if ffprobe is missing."""
    video = str(video)
    if not os.path.exists(video):
        raise FileNotFoundError(f"File not found: {video}")
    fp = ffprobe_path()
    if fp:
        try:
            return _probe_ffprobe(fp, video)
        except (json.JSONDecodeError, OSError, subprocess.SubprocessError):
            pass
    return _probe_ffmpeg(ffmpeg_path(), video)


# ----------------------------------------------------------------------------- runner
def _fmt_t(t: float) -> str:
    t = max(0, int(t))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Stop ``proc`` and everything it started.

    On Windows, ffmpeg is often a small launcher ("shim", e.g. Chocolatey's) that starts the
    real ffmpeg.exe. Killing only the launcher leaves the real ffmpeg running and still writing
    to our pipes, so a cancel would hang until it finished. ``taskkill /T`` kills the tree;
    it must run while the parent is still alive.
    """
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           timeout=15, **no_window_kwargs())
        except Exception:
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


LIBASS_MISSING_MSG = (
    "This ffmpeg cannot burn subtitles (it was built without libass). "
    "macOS: run 'brew install ffmpeg-full' (Homebrew's regular ffmpeg no longer includes libass). "
    "Windows: run 'winget install -e --id Gyan.FFmpeg'. Linux: install your distribution's "
    "full ffmpeg package. Subtitle files (.srt) and selectable tracks still work without it.")


def run_ffmpeg(args: list[str], reporter: Reporter | None, cancel: CancelToken | None,
               duration: float | None = None, cwd: str | None = None) -> None:
    """Run ``ffmpeg <args>`` with -progress pipe:1, report progress, kill on cancel.

    ``args`` excludes the ffmpeg executable itself. Raises Cancelled, or RuntimeError with the
    tail of stderr if ffmpeg fails.
    """
    reporter = reporter or NullReporter()
    if cancel is not None:
        cancel.raise_if_cancelled()
    cmd = [ffmpeg_path(), "-hide_banner", "-nostdin", "-progress", "pipe:1", "-nostats"] + list(args)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            cwd=cwd, text=True, encoding="utf-8", errors="replace", bufsize=1,
                            **no_window_kwargs())
    tail: collections.deque[str] = collections.deque(maxlen=40)

    def _read_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                tail.append(line)

    t_err = threading.Thread(target=_read_err, daemon=True)
    t_err.start()

    def _kill() -> None:
        kill_process_tree(proc)

    unregister = cancel.register(_kill) if cancel is not None else (lambda: None)
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key in ("out_time_us", "out_time_ms") and duration and duration > 0:
                try:
                    t = int(val) / 1_000_000.0
                except ValueError:
                    continue
                reporter.progress(min(1.0, max(0.0, t / duration)), f"{_fmt_t(t)} / {_fmt_t(duration)}")
            elif key == "progress" and val == "end" and duration:
                reporter.progress(1.0, f"{_fmt_t(duration)} / {_fmt_t(duration)}")
        proc.wait()
        t_err.join(5.0)
    finally:
        unregister()
        _kill()
        try:
            proc.wait(5)
        except Exception:
            pass
    if cancel is not None and cancel.cancelled:
        raise Cancelled("Cancelled by user")
    if proc.returncode != 0:
        msg = "\n".join(list(tail)[-12:])
        raise RuntimeError(f"ffmpeg failed (exit code {proc.returncode}):\n{msg}")


# ----------------------------------------------------------------------------- audio / frames
CLEANUP_FILTER = "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=11"


def extract_audio(video: str, wav_out: str, cleanup: bool, cancel: CancelToken | None = None,
                  reporter: Reporter | None = None) -> None:
    """Mono 16 kHz pcm_s16le WAV for Whisper; optional high-pass + loudness normalisation."""
    info = probe(video)
    if not info["has_audio"]:
        raise NoAudioError(f"'{Path(video).name}' has no audio track, so there is nothing to "
                           "transcribe. Check that the file plays with sound.")
    Path(wav_out).parent.mkdir(parents=True, exist_ok=True)
    args = ["-y", "-i", str(video), "-map", "0:a:0", "-vn", "-sn", "-dn", "-ac", "1", "-ar", "16000"]
    if cleanup:
        args += ["-af", CLEANUP_FILTER]
    args += ["-c:a", "pcm_s16le", str(wav_out)]
    try:
        run_ffmpeg(args, reporter, cancel, duration=info["duration"] or None)
    except RuntimeError:
        if not cleanup:
            raise
        # A filter problem should not block the job: retry without the clean-up filter.
        (reporter or NullReporter()).log("Audio clean-up filter failed; extracting the audio as is.",
                                         "warning")
        args = [a for a in args]
        i = args.index("-af")
        del args[i:i + 2]
        run_ffmpeg(args, reporter, cancel, duration=info["duration"] or None)


def grab_frame(video: str, t: float, png_out: str) -> bool:
    """Save one frame at ``t`` seconds as PNG (GUI style preview). Returns True on success."""
    exe = find_ffmpeg()
    if not exe:
        return False
    try:
        Path(png_out).parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([exe, "-hide_banner", "-nostdin", "-y", "-ss", f"{max(0.0, t):.3f}", "-i",
                            str(video), "-frames:v", "1", "-an", "-sn", str(png_out)],
                           capture_output=True, timeout=60, **no_window_kwargs())
        return r.returncode == 0 and os.path.isfile(png_out) and os.path.getsize(png_out) > 0
    except (OSError, subprocess.SubprocessError):
        return False
