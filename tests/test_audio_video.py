"""ffmpeg integration: probe, audio extraction, cancellable runner, burn-in and embedded tracks."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import requires_ffmpeg, requires_libass
from lisan.config import OutputConfig, StyleConfig
from lisan.core import audio, video
from lisan.models import Cue
from lisan.progress import CallbackReporter, Cancelled, CancelToken

pytestmark = requires_ffmpeg


def ffprobe_json(path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        pytest.skip("ffprobe is not installed")
    r = subprocess.run([exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def rec():
    events = []
    return events, CallbackReporter(lambda k, p: events.append((k, p)))


def test_probe(test_video):
    info = audio.probe(str(test_video))
    assert info["width"] == 320 and info["height"] == 240
    assert info["duration"] == pytest.approx(4.0, abs=0.15)
    assert info["fps"] == pytest.approx(25.0)
    assert info["has_audio"] and info["audio_streams"] == 1 and info["has_video"]
    assert info["video_codec"] == "h264" and info["audio_codec"] == "aac"


def test_probe_fallback_without_ffprobe(test_video):
    info = audio._probe_ffmpeg(audio.ffmpeg_path(), str(test_video))
    assert (info["width"], info["height"]) == (320, 240)
    assert info["duration"] == pytest.approx(4.0, abs=0.15)
    assert info["has_audio"] and info["has_video"] and info["video_codec"] == "h264"


def test_probe_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        audio.probe(str(tmp_path / "nope.mp4"))


@pytest.mark.parametrize("cleanup", [True, False])
def test_extract_audio(test_video, tmp_path, cleanup):
    wav = tmp_path / f"a{int(cleanup)}.wav"
    events, rep = rec()
    audio.extract_audio(str(test_video), str(wav), cleanup=cleanup, reporter=rep)
    s = ffprobe_json(wav)["streams"][0]
    assert s["codec_name"] == "pcm_s16le" and s["sample_rate"] == "16000" and s["channels"] == 1
    assert float(ffprobe_json(wav)["format"]["duration"]) == pytest.approx(4.0, abs=0.2)
    assert any(k == "progress" for k, _ in events)


def test_extract_audio_without_audio_stream(silent_video, tmp_path):
    with pytest.raises(audio.NoAudioError, match="no audio track"):
        audio.extract_audio(str(silent_video), str(tmp_path / "x.wav"), cleanup=True)


def test_run_ffmpeg_cancel(tmp_path):
    token = CancelToken()
    threading.Timer(0.7, token.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        audio.run_ffmpeg(["-y", "-re", "-f", "lavfi", "-i", "testsrc=duration=60", "-f", "null", "-"],
                         None, token, duration=60)
    assert time.monotonic() - t0 < 10


def test_run_ffmpeg_error_has_stderr_tail(tmp_path):
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        audio.run_ffmpeg(["-y", "-i", str(tmp_path / "missing.mp4"), str(tmp_path / "o.mp4")], None, None)


def test_grab_frame(test_video, tmp_path):
    png = tmp_path / "f.png"
    assert audio.grab_frame(str(test_video), 1.0, str(png))
    assert png.read_bytes()[:4] == b"\x89PNG"


def _gray_bottom(path: Path, t: float) -> bytes:
    r = subprocess.run([audio.ffmpeg_path(), "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                        "-vf", "crop=320:70:0:170,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, check=True)
    return r.stdout


def _write_two_cue_ass(path: Path) -> None:
    path.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 240\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,28,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,6,0,2,"
        "10,10,12,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.20,0:00:01.80,Default,,0,0,0,,HELLO WORLD\n"
        "Dialogue: 0,0:00:02.00,0:00:03.80,Default,,0,0,0,,SECOND CUE\n", encoding="utf-8")


@requires_libass
def test_burn_with_libx264(test_video, tmp_path):
    ass = tmp_path / "two cues.ass"
    _write_two_cue_ass(ass)
    out = tmp_path / "out dir" / "burned [x].mp4"     # spaces/brackets: no filter escaping needed
    cfg = OutputConfig(video_encoder="libx264", quality_crf=23, encoder_preset="ultrafast")
    events, rep = rec()
    res = video.burn(str(test_video), str(ass), str(out), StyleConfig(), cfg, rep, CancelToken())
    assert res == str(out.resolve()) and out.exists()
    assert not list(out.parent.glob("*.partial*"))
    streams = ffprobe_json(out)["streams"]
    assert [s["codec_type"] for s in streams] == ["video", "audio"]
    assert streams[0]["codec_name"] == "h264" and streams[0]["pix_fmt"] == "yuv420p"
    assert streams[1]["codec_name"] == "aac"            # copied
    assert float(ffprobe_json(out)["format"]["duration"]) == pytest.approx(4.0, abs=0.2)
    # the subtitle box really is in the picture: bottom strip differs from the source frame
    a, b = _gray_bottom(test_video, 1.0), _gray_bottom(out, 1.0)
    diff = sum(abs(x - y) for x, y in zip(a, b, strict=False)) / len(a)
    assert diff > 8, diff
    assert any(k == "progress" for k, _ in events)


@requires_libass
def test_burn_from_cues_and_encoder_fallback(test_video, tmp_path):
    cues = [Cue(0.2, 1.8, "مرحبا بالعالم"), Cue(2.0, 3.8, "Second")]
    out = tmp_path / "fallback.mp4"
    # an encoder this ffmpeg cannot open (no NVIDIA GPU here) -> automatic retry with libx264
    cfg = OutputConfig(video_encoder="h264_nvenc", encoder_preset="ultrafast")
    events, rep = rec()
    res = video.burn(str(test_video), cues, str(out), StyleConfig(), cfg, rep, CancelToken(), lang="ar")
    assert res and out.exists()
    assert ffprobe_json(out)["streams"][0]["codec_name"] == "h264"
    logs = [p["message"] for k, p in events if k == "log"]
    assert any("retrying with libx264" in m for m in logs)


def test_choose_encoders_auto_ends_with_libx264():
    encs = video.choose_encoders(OutputConfig(video_encoder="auto"))
    assert encs[-1] == "libx264"
    assert video.choose_encoders(OutputConfig(video_encoder="libx264")) == ["libx264"]


def test_burn_audio_only_skipped(audio_only, tmp_path):
    events, rep = rec()
    assert video.burn(str(audio_only), [Cue(0, 1, "x")], str(tmp_path / "o.mp4"), StyleConfig(),
                      OutputConfig(), rep, None) == ""
    assert any(p.get("level") == "warning" for k, p in events if k == "log")


def _srt(path: Path, lines: list[str]) -> Path:
    blocks = [f"{i}\n00:00:0{i - 1},200 --> 00:00:0{i},800\n{t}\n" for i, t in enumerate(lines, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


@pytest.mark.parametrize("container,codec", [("mkv", "subrip"), ("mp4", "mov_text")])
def test_embed_two_tracks(test_video, tmp_path, container, codec):
    ar = _srt(tmp_path / "v.ar.srt", ["‏مرحبا", "‏العالم"])
    en = _srt(tmp_path / "v.en.srt", ["Hello", "World"])
    out = tmp_path / f"v.subtitled.{container}"
    res = video.embed(str(test_video), [(str(ar), "ar", True), (str(en), "en", False)], str(out), container,
                      None, CancelToken())
    assert res == str(out.resolve())
    streams = ffprobe_json(out)["streams"]
    subs = [s for s in streams if s["codec_type"] == "subtitle"]
    assert [s["codec_type"] for s in streams[:2]] == ["video", "audio"]
    assert len(subs) == 2 and all(s["codec_name"] == codec for s in subs)
    langs = [s.get("tags", {}).get("language") for s in subs]
    assert langs == ["ara", "eng"]
    assert subs[0]["disposition"]["default"] == 1 and subs[1]["disposition"]["default"] == 0
    if container == "mkv":
        assert [s["tags"].get("title") for s in subs] == ["Arabic", "English"]
    # streams were copied, not re-encoded
    assert streams[0]["codec_name"] == "h264" and streams[1]["codec_name"] == "aac"


def test_encoders_listed():
    assert "libx264" in audio.encoders()


@requires_libass
def test_has_libass():
    assert audio.has_libass()


def test_burn_without_libass_gives_clear_error(test_video, tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "has_libass", lambda: False)
    with pytest.raises(RuntimeError, match="ffmpeg-full"):
        video.burn(str(test_video), [Cue(0.2, 1.0, "x")], str(tmp_path / "o.mp4"), StyleConfig(),
                   OutputConfig(), None, CancelToken())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher (shim) behaviour")
def test_cancel_kills_real_ffmpeg_behind_a_launcher(tmp_path, monkeypatch):
    """Chocolatey installs ffmpeg as a launcher that starts the real ffmpeg.exe. Cancel must
    stop the real one too, otherwise we wait for it to finish (60 s here)."""
    shim = tmp_path / "ffmpeg_shim.bat"
    shim.write_text(f'@"{audio.ffmpeg_path()}" %*\n', encoding="utf-8")
    monkeypatch.setattr(audio, "ffmpeg_path", lambda: str(shim))
    token = CancelToken()
    threading.Timer(1.5, token.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        audio.run_ffmpeg(["-y", "-re", "-f", "lavfi", "-i", "testsrc=duration=60", "-f", "null", "-"],
                         None, token, duration=60)
    assert time.monotonic() - t0 < 15
