"""End-to-end pipeline on a generated video with fake transcription/translation workers.

The fakes run in REAL spawned subprocesses (tests/lisan_test_helpers.py), except the in-thread
LLM path, which uses a scripted LLMTranslator.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import lisan_test_helpers as H
from conftest import requires_ffmpeg, requires_libass
from lisan.config import JobConfig
from lisan.core import pipeline
from lisan.core.writers import read_srt
from lisan.progress import CallbackReporter, CancelToken
from lisan.translate.protocol import LLMTranslator

pytestmark = requires_ffmpeg


class FakeLLM(LLMTranslator):
    """In-thread backend: answers the JSON protocol like a perfect model."""
    needs_subprocess = False
    instances: list["FakeLLM"] = []

    def __init__(self, cfg, reporter=None):
        super().__init__(cfg, reporter)
        self.loaded = self.unloaded = False
        self.target = ""
        FakeLLM.instances.append(self)

    def load(self):
        self.loaded = True

    def unload(self):
        self.unloaded = True

    def translate(self, items, source_lang, target_lang, cancel=None, cache=None):
        self.target = target_lang
        return super().translate(items, source_lang, target_lang, cancel, cache)

    def complete(self, system, user, max_tokens):
        payload = json.loads(user[user.index("{"):user.rindex("}") + 1])
        return json.dumps({"items": [{"id": it["id"], "segments": [H.fake_segment(s, self.target)
                                                                    for s in it["segments"]]}
                                     for it in payload["items"]]}, ensure_ascii=False)


def make_cfg(tmp_path: Path, backend: str = "openai") -> JobConfig:
    cfg = JobConfig()
    cfg.transcription.punctuation = "off"
    cfg.translation.backend = backend
    cfg.translation.model = "fake-model"
    cfg.translation.target_languages = ["ar", "fr"]
    cfg.output.output_dir = str(tmp_path / "out")
    cfg.output.burn = True
    cfg.output.burn_languages = ["ar"]
    cfg.output.embed = True
    cfg.output.embed_container = "mkv"
    cfg.output.video_encoder = "libx264"
    cfg.output.encoder_preset = "ultrafast"
    return cfg


@pytest.fixture
def video(tmp_path, test_video) -> str:
    dst = tmp_path / test_video.name
    shutil.copy(test_video, dst)
    return str(dst)


@pytest.fixture
def fakes(monkeypatch):
    FakeLLM.instances.clear()
    monkeypatch.setattr(pipeline, "_transcribe_entry", lambda: H.fake_transcribe)
    monkeypatch.setattr(pipeline, "_translate_entry", lambda: H.fake_translate_worker)
    monkeypatch.setattr(pipeline, "_get_translator", lambda cfg, rep: FakeLLM(cfg, rep))


def recorder():
    events: list = []
    return events, CallbackReporter(lambda k, p: events.append((k, p)))


def assert_monotonic_srt(path: Path) -> list:
    cues = read_srt(path)
    assert cues, path
    for a, b in zip(cues, cues[1:], strict=False):
        assert a.start <= a.end <= b.start + 1e-6, (a, b)
    assert all(c.end > c.start for c in cues)
    return cues


def ffprobe_streams(path) -> list[dict]:
    exe = shutil.which("ffprobe") or pytest.skip("ffprobe missing")
    r = subprocess.run([exe, "-v", "error", "-show_streams", "-of", "json", str(path)], capture_output=True,
                       text=True, check=True)
    return json.loads(r.stdout)["streams"]


@requires_libass
def test_run_job_end_to_end(video, tmp_path, fakes):
    cfg = make_cfg(tmp_path)
    events, rep = recorder()
    res = pipeline.run_job(video, cfg, rep, CancelToken())
    assert res.success, res.error
    out = Path(res.output_dir)
    stem = Path(video).stem
    for name in (f"{stem}.en.srt", f"{stem}.ar.srt", f"{stem}.fr.srt", f"{stem}.ar.burned.mp4",
                 f"{stem}.subtitled.mkv"):
        assert (out / name).exists(), name
        assert str(out / name) in [str(Path(f)) for f in res.files] or \
            any(Path(f).resolve() == (out / name).resolve() for f in res.files)
    en = assert_monotonic_srt(out / f"{stem}.en.srt")
    ar = assert_monotonic_srt(out / f"{stem}.ar.srt")
    fr = assert_monotonic_srt(out / f"{stem}.fr.srt")
    assert all(re.search(r"[\u0600-\u06ff]", c.text) for c in ar)
    assert all(c.text.startswith("FR ") or "FR " in c.text for c in fr)
    assert "\u200f" in (out / f"{stem}.ar.srt").read_text(encoding="utf-8")   # RTL marks
    assert en[0].start < 1.0 and en[-1].end <= 4.5
    # stages announced in order, with consistent totals
    stages = [p["name"] for k, p in events if k == "stage"]
    assert stages == ["Preparing audio", "Transcribing", "Restoring punctuation", "Building sentences",
                      "Translating", "Writing subtitles", "Burning subtitles", "Embedding subtitles"]
    assert {p["total"] for k, p in events if k == "stage"} == {8}
    # caches + log
    wd = out / ".lisan"
    assert (wd / "transcript.json").exists() and (wd / "job.log").exists()
    assert (wd / "translations.ar.json").exists() and (wd / "translations.fr.json").exists()
    assert "Embedding subtitles" in (wd / "job.log").read_text(encoding="utf-8")
    assert res.transcript_path == str(wd / "transcript.json")
    # the in-thread translator was loaded once and unloaded
    assert len(FakeLLM.instances) == 1 and FakeLLM.instances[0].loaded and FakeLLM.instances[0].unloaded
    # embedded tracks: translations first (default), then the original
    subs = [s for s in ffprobe_streams(out / f"{stem}.subtitled.mkv") if s["codec_type"] == "subtitle"]
    assert [s["tags"]["language"] for s in subs] == ["ara", "fre", "eng"]
    assert subs[0]["disposition"]["default"] == 1
    burned = ffprobe_streams(out / f"{stem}.ar.burned.mp4")
    assert [s["codec_type"] for s in burned] == ["video", "audio"]


def test_rerun_uses_caches(video, tmp_path, fakes, monkeypatch):
    cfg = make_cfg(tmp_path)
    cfg.output.burn = cfg.output.embed = False
    assert pipeline.run_job(video, cfg, None, CancelToken()).success
    # second run: transcription and translation must come from the cache
    monkeypatch.setattr(pipeline, "_transcribe_entry", lambda: H.failing_transcribe)

    class NoCalls(FakeLLM):
        def complete(self, system, user, max_tokens):
            raise AssertionError("translation should come from the cache")
    monkeypatch.setattr(pipeline, "_get_translator", lambda c, r: NoCalls(c, r))
    events, rep = recorder()
    res = pipeline.run_job(video, cfg, rep, CancelToken())
    assert res.success, res.error
    logs = " ".join(p["message"] for k, p in events if k == "log")
    assert "saved transcript" in logs and "already translated" in logs


def test_produce_outputs_with_subprocess_translator(video, tmp_path, fakes):
    cfg = make_cfg(tmp_path, backend="transformers")    # needs_subprocess -> spawned worker
    cfg.output.burn = False
    cfg.output.embed_container = "mp4"
    cfg.output.write_vtt = True
    cfg.output.write_ass = True
    cfg.style.bilingual = True
    events, rep = recorder()
    transcript = pipeline.transcribe_video(video, cfg, rep, CancelToken())
    assert transcript.language == "en" and transcript.sentences
    assert all(s.words for s in transcript.sentences)
    res = pipeline.produce_outputs(video, transcript, cfg, rep, CancelToken())
    assert res.success
    out = Path(res.output_dir)
    stem = Path(video).stem
    for lang in ("en", "ar", "fr"):
        for ext in ("srt", "vtt", "ass"):
            assert (out / f"{stem}.{lang}.{ext}").exists()
        assert_monotonic_srt(out / f"{stem}.{lang}.srt")
    ass = (out / f"{stem}.ar.ass").read_text(encoding="utf-8")
    assert "Secondary" in ass                          # bilingual: original language on top
    subs = [s for s in ffprobe_streams(out / f"{stem}.subtitled.mp4") if s["codec_type"] == "subtitle"]
    assert len(subs) == 3 and all(s["codec_name"] == "mov_text" for s in subs)
    assert any("fake translating to ar" in p["message"] for k, p in events if k == "log")
    # stage numbering continues across the two calls
    idx = [p["index"] for k, p in events if k == "stage"]
    assert idx == sorted(idx) and idx[0] == 1


def test_source_only_and_no_source(video, tmp_path, fakes):
    cfg = make_cfg(tmp_path)
    cfg.translation.backend = "none"
    cfg.output.burn = cfg.output.embed = False
    res = pipeline.run_job(video, cfg, None, CancelToken())
    assert res.success
    assert [Path(f).name for f in res.files] == [f"{Path(video).stem}.en.srt"]

    cfg2 = make_cfg(tmp_path / "b")
    cfg2.output.include_source = False
    cfg2.output.burn = cfg2.output.embed = False
    res2 = pipeline.run_job(video, cfg2, None, CancelToken())
    names = sorted(Path(f).name for f in res2.files)
    assert names == sorted([f"{Path(video).stem}.ar.srt", f"{Path(video).stem}.fr.srt"])


def test_validation_errors(video, tmp_path, fakes, audio_only):
    cfg = make_cfg(tmp_path)
    res = pipeline.run_job(str(tmp_path / "missing.mp4"), cfg, None, CancelToken())
    assert not res.success and "does not exist" in res.error

    none = make_cfg(tmp_path)
    none.output.write_srt = none.output.burn = none.output.embed = False
    res = pipeline.run_job(video, none, None, CancelToken())
    assert not res.success and "Nothing to produce" in res.error

    burn_only = make_cfg(tmp_path)
    burn_only.output.write_srt = burn_only.output.embed = False
    a = tmp_path / audio_only.name
    shutil.copy(audio_only, a)
    res = pipeline.run_job(str(a), burn_only, None, CancelToken())
    assert not res.success and "audio file" in res.error

    with_srt = make_cfg(tmp_path)          # audio-only + SRT: burn/embed are skipped with a warning
    res = pipeline.run_job(str(a), with_srt, None, CancelToken())
    assert res.success, res.error
    assert any("audio file" in w for w in res.warnings)
    assert all(Path(f).suffix == ".srt" for f in res.files)


@requires_libass
def test_transcript_txt_roundtrip_and_edit(video, tmp_path, fakes):
    cfg = make_cfg(tmp_path)
    transcript = pipeline.transcribe_video(video, cfg, None, CancelToken())
    txt = tmp_path / "t.en.txt"
    pipeline.export_transcript_txt(transcript, txt)
    lines = txt.read_text(encoding="utf-8").splitlines()
    data = [l for l in lines if not l.startswith("#")]
    assert len(data) == len(transcript.sentences)
    assert re.match(r"\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d \| ", data[0])

    same = pipeline.import_transcript_txt(txt, transcript)
    assert [s.text for s in same.sentences] == [s.text for s in transcript.sentences]
    assert not any(s.edited for s in same.sentences)
    assert same.sentences[0].words[0].start == transcript.sentences[0].words[0].start

    edited = list(lines)
    i = lines.index(data[0])
    edited[i] = data[0].replace("Hello there", "Hello Lisan")
    txt.write_text("\n".join(edited), encoding="utf-8")
    new = pipeline.import_transcript_txt(txt, transcript)
    assert new.sentences[0].edited and "Lisan" in new.sentences[0].text
    s0 = new.sentences[0]
    assert s0.words and s0.words[0].start >= s0.start - 1e-6 and s0.words[-1].end <= s0.end + 1e-6

    res = pipeline.produce_outputs(video, new, cfg, None, CancelToken())
    assert res.success
    srt = Path(res.output_dir) / f"{Path(video).stem}.en.srt"
    assert "Lisan" in srt.read_text(encoding="utf-8")
    # the edited transcript was saved and is reused (edits win)
    again = pipeline.transcribe_video(video, cfg, None, CancelToken())
    assert "Lisan" in again.sentences[0].text


@requires_libass
def test_burn_existing(video, tmp_path, fakes):
    srt = tmp_path / "My Video.ar.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:02,000\n\u200fمرحبا\n\n2\n00:00:02,200 --> 00:00:03,500\n"
                   "\u200fبالعالم\n", encoding="utf-8")
    cfg = make_cfg(tmp_path)
    events, rep = recorder()
    out = pipeline.burn_existing(video, str(srt), cfg, rep, CancelToken())
    assert out.endswith(".ar.burned.mp4") and Path(out).exists()
    assert [s["codec_type"] for s in ffprobe_streams(out)] == ["video", "audio"]


def test_job_stage_names():
    cfg = JobConfig()
    cfg.translation.target_languages = []
    assert pipeline.job_stage_names(cfg) == pipeline.TRANSCRIBE_STAGES + ["Writing subtitles"]


@requires_libass
def test_cli_flows(video, tmp_path, fakes, capsys):
    from lisan import cli
    out = tmp_path / "cli out"
    common = ["--translator", "openai", "--model", "fake", "--punctuation", "off", "--out", str(out)]
    stem = Path(video).stem

    assert cli.main([video, "--transcribe-only"] + common) == 0
    txt = out / stem / f"{stem}.en.txt"
    assert txt.exists() and (out / stem / f"{stem}.en.srt").exists()
    assert "--from-transcript" in capsys.readouterr().out

    txt.write_text(txt.read_text(encoding="utf-8").replace("Hello there", "Hello Lisan"), encoding="utf-8")
    assert cli.main([video, "--from-transcript", str(txt), "--to", "ar,fr", "--burn", "ar", "--embed",
                     "--container", "mp4"] + common) == 0
    files = {p.name for p in (out / stem).iterdir()}
    assert {f"{stem}.ar.srt", f"{stem}.fr.srt", f"{stem}.ar.burned.mp4", f"{stem}.subtitled.mp4"} <= files
    assert "Lisan" in (out / stem / f"{stem}.en.srt").read_text(encoding="utf-8")

    assert cli.main([video, "--from-srt", str(out / stem / f"{stem}.ar.srt")] + common) == 0

    cfg_file = tmp_path / "job.json"
    assert cli.main(["--to", "de", "--refine", "--whisper", "large-v3-turbo", "--save-config", str(cfg_file)]) == 0
    saved = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert saved["translation"]["target_languages"] == ["de"] and saved["translation"]["refine"] is True
    args = cli.build_parser().parse_args(["--config", str(cfg_file), "--to", "es", "--no-srt", "--vtt"])
    c = cli.config_from_args(args)
    assert c.translation.target_languages == ["es"] and c.transcription.model == "large-v3-turbo"
    assert c.output.write_srt is False and c.output.write_vtt is True

    assert cli.main([str(tmp_path / "missing.mp4")] + common) == 1
    assert cli.main([]) == 2


@requires_libass
def test_review_deletion_without_edits_is_kept(video, tmp_path, fakes):
    cfg = make_cfg(tmp_path)
    transcript = pipeline.transcribe_video(video, cfg, None, CancelToken())
    n = len(transcript.sentences)
    assert n >= 2
    transcript.sentences = transcript.sentences[1:]      # review dialog: first line cleared
    res = pipeline.produce_outputs(video, transcript, cfg, None, CancelToken())
    assert res.success
    again = pipeline.transcribe_video(video, cfg, None, CancelToken())
    assert len(again.sentences) == n - 1
