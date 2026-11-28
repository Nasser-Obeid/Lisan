"""Shared pytest configuration.

Engineers: append your own fixtures below; keep each block self-contained.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ------------------------------------------------------------------ segmentation / timing helpers
import pytest  # noqa: E402

from lisan.models import Word  # noqa: E402

REFERENCE_DIR = Path("/home/claude/reference")
REFERENCE_EN_SRT = REFERENCE_DIR / "Timeline 1.en.srt"


def make_words(text: str, start: float = 0.0, word_dur: float = 0.3, gap: float = 0.05,
               pauses: dict | None = None) -> list[Word]:
    """Evenly timed words from ``text``. ``pauses={i: seconds}`` adds silence after word i."""
    pauses = pauses or {}
    out, t = [], start
    for i, tok in enumerate(text.split()):
        out.append(Word(tok, round(t, 3), round(t + word_dur, 3)))
        t += word_dur + gap + pauses.get(i, 0.0)
    return out


@pytest.fixture
def words_factory():
    return make_words


# ------------------------------------------------------------------ media / worker helpers (core engine)
import shutil as _shutil  # noqa: E402
import subprocess as _subprocess  # noqa: E402

HAS_FFMPEG = bool(_shutil.which("ffmpeg"))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:          # spawned workers import lisan_test_helpers from here
    sys.path.insert(0, str(TESTS_DIR))

requires_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")


def _make_test_video(path: Path, seconds: float = 4.0, audio: bool = True, video: bool = True) -> Path:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if video:
        cmd += ["-f", "lavfi", "-i", f"testsrc=size=320x240:rate=25:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}"]
    if video:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "96k"]
    cmd += ["-shortest", str(path)]
    _subprocess.run(cmd, check=True)
    return path


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory):
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    return tmp_path_factory.mktemp("media")


@pytest.fixture(scope="session")
def test_video(media_dir) -> Path:
    """4-second 320x240 testsrc video with a 440 Hz sine tone (mp4, h264 + aac)."""
    return _make_test_video(media_dir / "Test Video.mp4")


@pytest.fixture(scope="session")
def silent_video(media_dir) -> Path:
    return _make_test_video(media_dir / "silent.mp4", audio=False)


@pytest.fixture(scope="session")
def audio_only(media_dir) -> Path:
    return _make_test_video(media_dir / "tone.m4a", video=False)


# ------------------------------------------------------------------ libass (burn-in) availability
def _has_libass() -> bool:
    if not HAS_FFMPEG:
        return False
    try:
        from lisan.core import audio as _audio
        return _audio.has_libass()
    except Exception:
        return False


HAS_LIBASS = _has_libass()
# Homebrew's regular "ffmpeg" has no libass since Jan 2026 ("brew install ffmpeg-full" has it).
requires_libass = pytest.mark.skipif(not HAS_LIBASS, reason="this ffmpeg has no libass (cannot burn)")


# ------------------------------------------------------------------ GitHub Actions annotations
# Full CI logs need a GitHub login, but annotations are public. Post each failing test as an
# annotation so anyone can see *what* failed from the run page.
import os as _os  # noqa: E402


def pytest_runtest_logreport(report):
    if _os.environ.get("GITHUB_ACTIONS") != "true" or not report.failed:
        return
    text = str(getattr(report, "longreprtext", "") or report.longrepr or "")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    errs = [ln for ln in lines if ln.lstrip().startswith("E ")]
    msg = "\n".join((errs or lines)[-12:])[:1500]
    msg = msg.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    title = f"{report.nodeid} ({report.when})".replace(",", "%2C").replace("::", " :: ")
    out = sys.__stdout__
    if out is not None:
        out.write(f"\n::error title={title}::{msg}\n")
        out.flush()
