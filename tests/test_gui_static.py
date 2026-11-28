"""Static checks for the GUI package, plus a real round-trip test when PySide6 is installed.

* Every file in lisan/gui compiles.
* No Qt5-style enums / exec_() calls.
* The pure helpers (lisan.gui.logic, lisan.gui.state) work without Qt.
* If PySide6 is importable: build MainWindow offscreen and check that a JobConfig survives
  apply_config() -> gather_config() unchanged (i.e. every field is reachable in the GUI).

PySide6 is never imported at module level here.
"""
from __future__ import annotations

import py_compile
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "lisan" / "gui"
GUI_FILES = sorted(GUI.rglob("*.py"))


def _pyside_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("PySide6") is not None
    except Exception:
        return False


# ----------------------------------------------------------------------------- static
@pytest.mark.parametrize("path", GUI_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_gui_file_compiles(path: Path) -> None:
    py_compile.compile(str(path), doraise=True)


def test_expected_files_exist() -> None:
    for rel in ("__init__.py", "app.py", "main_window.py", "theme.py", "icons.py", "runner.py",
                "state.py", "widgets/__init__.py", "widgets/drop_zone.py",
                "widgets/language_picker.py", "widgets/color_button.py",
                "widgets/style_preview.py", "widgets/collapsible.py", "tabs/__init__.py",
                "tabs/output_tab.py", "tabs/models_tab.py", "tabs/style_tab.py",
                "tabs/timing_tab.py", "tabs/log_tab.py", "dialogs/__init__.py",
                "dialogs/review_dialog.py", "dialogs/doctor_dialog.py",
                "dialogs/burn_dialog.py", "dialogs/summary_dialog.py"):
        assert (GUI / rel).is_file(), rel


QT5_PATTERNS = [
    r"\bexec_\(",
    r"\bQt\.Align(Center|Left|Right|Top|Bottom|HCenter|VCenter)\b",
    r"\bQt\.(UserRole|DisplayRole|ToolTipRole|ForegroundRole|Checked|Unchecked|Horizontal|Vertical)\b",
    r"\bQt\.(ItemIsEditable|ItemIsEnabled|ItemIsUserCheckable|ItemIsSelectable)\b",
    r"\bQt\.(PointingHandCursor|transparent|NoPen|RoundJoin|LeftButton|QueuedConnection)\b",
    r"\bQSizePolicy\.(Expanding|Preferred|Fixed|Minimum|Maximum)\b",
    r"\bQDialogButtonBox\.(Ok|Cancel|AcceptRole|RejectRole)\b",
    r"\bQMessageBox\.(Yes|No|Ok|Cancel|Close|Information|Warning|Critical|AcceptRole|RejectRole)\b",
    r"\bQAbstractItemView\.(SelectRows|NoEditTriggers|SingleSelection|ExtendedSelection)\b",
    r"\bQHeaderView\.(Stretch|ResizeToContents|Interactive)\b",
    r"\bQPainter\.(Antialiasing|TextAntialiasing|SmoothPixmapTransform)\b",
    r"\bQLineEdit\.(Password|Normal)\b",
    r"\bQFrame\.(NoFrame|StyledPanel)\b",
]


def test_no_qt5_style_enums() -> None:
    bad = []
    for path in GUI_FILES:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pat in QT5_PATTERNS:
                if re.search(pat, line):
                    bad.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not bad, "Qt5-style API found:\n" + "\n".join(bad)


def test_engine_imports_are_lazy() -> None:
    """lisan.core / lisan.translate must only be imported inside functions in the GUI."""
    bad = []
    for path in GUI_FILES:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.match(r"^(from|import)\s+(\.\.+core|\.\.+translate|lisan\.core|lisan\.translate)\b", line):
                bad.append(f"{path.relative_to(ROOT)}:{n}: {line}")
    assert not bad, "Top-level engine imports:\n" + "\n".join(bad)


# ----------------------------------------------------------------------------- pure helpers
def test_logic_helpers(tmp_path: Path) -> None:
    from lisan.config import JobConfig
    from lisan.gui import logic

    assert logic.sample_text("ar").startswith("هذا مثال")
    assert logic.sample_text("xx-unknown") == logic.SAMPLE_TEXTS["en"]
    for code in ("ar", "en", "es", "fr", "de", "zh", "ja", "ko", "ru", "hi", "tr", "fa", "ur",
                 "he", "pt", "it", "id"):
        assert "\n" in logic.SAMPLE_TEXTS[code], code
    assert logic.format_duration(3725) == "1:02:05"
    assert logic.format_duration(65) == "1:05"
    assert logic.format_time(62.5) == "0:01:02.500"
    assert logic.stage_label(0, 3, "Translating to Arabic", 2, 3, 0.42) == \
        "Video 1 of 3 · Translating to Arabic (2/3) · 42%"
    assert logic.running_status("Transcribing", 0.42) == "Transcribing 42%"
    assert 0.0 <= logic.video_fraction("outputs", 2, 3, 0.5) <= 1.0
    assert logic.overall_fraction(1, 2, 0.5) == pytest.approx(0.75)

    # collect_media: folders are expanded, non-media files are skipped, duplicates ignored
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.mp4").write_bytes(b"")
    (tmp_path / "sub" / "b.MP3").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("x")
    media, skipped = logic.collect_media([str(tmp_path), str(tmp_path / "a.mp4"),
                                          str(tmp_path / "notes.txt")])
    assert sorted(Path(m).name for m in media) == ["a.mp4", "b.MP3"]
    assert skipped == 1

    # validation
    cfg = JobConfig()
    keys = {i.key for i in logic.validate_job(cfg, [])}
    assert "no_videos" in keys
    cfg.translation.target_languages = ["ar"]
    cfg.output.burn = True
    cfg.output.burn_languages = ["fr"]
    keys = {i.key for i in logic.validate_job(cfg, ["x.mp4", "y.mp3"])}
    assert {"burn_lang", "audio_only"} <= keys
    cfg.output.burn_languages = ["ar"]
    cfg.translation.backend = "openai"
    cfg.translation.base_url = "https://api.openai.com/v1"
    cfg.translation.model = "gpt-4.1-mini"
    issues = logic.validate_job(cfg, ["x.mp4"], env={})
    assert any(i.key == "no_api_key" for i in issues)
    cfg.translation.api_key = "sk-x"
    assert not [i for i in logic.validate_job(cfg, ["x.mp4"], env={}) if i.level == "error"]
    cfg.output.write_srt = cfg.output.burn = False
    assert any(i.key == "no_output" for i in logic.validate_job(cfg, ["x.mp4"], env={}))

    from lisan.catalog import OPENAI_PRESETS
    assert logic.provider_for_url("https://api.openai.com/v1/", OPENAI_PRESETS) == "openai"
    assert logic.provider_for_url("https://example.org/v1", OPENAI_PRESETS) == "custom"


def test_gui_state_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from lisan.gui import state as st
    monkeypatch.setattr(st, "state_path", lambda: tmp_path / "gui_state.json")
    s = st.load_state()
    assert s["theme"] == "dark"
    s["theme"] = "light"
    s["last_folder"] = "/videos"
    st.save_state(s)
    again = st.load_state()
    assert again["theme"] == "light" and again["last_folder"] == "/videos"


# ----------------------------------------------------------------------------- real Qt
def _custom_config(out_dir: str):
    from lisan.config import JobConfig
    cfg = JobConfig()
    t = cfg.transcription
    t.model, t.language, t.device, t.compute_type = "large-v3-turbo", "ar", "cuda", "int8"
    t.beam_size, t.vad, t.vad_threshold = 3, False, 0.5
    t.vad_min_silence_ms, t.vad_speech_pad_ms = 600, 300
    t.names_and_terms, t.audio_cleanup, t.batched, t.batch_size = "Ahmed, DaVinci Resolve", False, True, 16
    t.punctuation, t.punctuation_model = "always", "someone/punct-model"
    tr = cfg.translation
    tr.backend, tr.model, tr.base_url, tr.api_key = "openai", "gpt-4.1", "https://api.openai.com/v1", "sk-test"
    tr.quantization, tr.target_languages = "8bit", ["fr", "ar"]
    tr.video_context, tr.custom_instructions = "A cooking show", "Keep it casual."
    tr.glossary, tr.refine, tr.batch_size = "subscribe = abonnez-vous", True, 4
    tr.context_sentences, tr.temperature, tr.max_retries, tr.request_timeout = 6, 0.3, 3, 120
    s = cfg.segmentation
    s.max_chars_per_line, s.max_lines, s.max_cue_duration, s.min_cue_duration = 38, 1, 6.0, 0.8
    s.min_gap, s.lead_in, s.linger, s.close_gap = 0.1, 0.1, 0.5, 0.4
    s.chunk_pause, s.sentence_pause, s.max_sentence_words, s.reading_speed_cps = 1.2, 2.5, 45, 15.0
    y = cfg.style
    y.preset, y.font, y.font_file, y.size_pct, y.bold, y.italic = "Classic", "DejaVu Sans", "", 6.5, True, True
    y.primary_color, y.outline_color, y.outline_width = "#FFFF00", "#101010", 3.0
    y.shadow, y.shadow_color, y.shadow_opacity = 2.0, "#222222", 0.4
    y.background, y.box_color, y.box_opacity, y.box_padding = "box", "#123456", 0.8, 8.0
    y.position, y.margin_v_pct, y.margin_h_pct = "top", 10.0, 5.0
    y.bilingual, y.secondary_size_pct, y.secondary_color = True, 3.0, "#ABCDEF"
    o = cfg.output
    o.output_dir, o.write_srt, o.write_vtt, o.write_ass = out_dir, False, True, True
    o.include_source, o.burn, o.burn_languages = False, True, ["src", "ar"]
    o.embed, o.embed_container, o.video_encoder = True, "mp4", "libx264"
    o.quality_crf, o.encoder_preset, o.rtl_marks, o.keep_work_files = 20, "slow", False, False
    cfg.review_transcript = True
    return cfg


@pytest.mark.skipif(not _pyside_available(), reason="PySide6 is not installed")
def test_main_window_config_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    from PySide6.QtWidgets import QApplication  # noqa: WPS433 - only inside the test

    from lisan.config import JobConfig
    from lisan.gui import theme
    from lisan.gui.main_window import MainWindow
    from lisan.gui.state import DEFAULTS

    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app, "dark")
    win = MainWindow(dict(DEFAULTS, engine_memory={}))
    try:
        win.apply_config(JobConfig())
        assert win.gather_config().to_dict() == JobConfig().to_dict()

        cfg = _custom_config(str(tmp_path / "out"))
        win.apply_config(cfg)
        got = win.gather_config().to_dict()
        want = cfg.to_dict()
        diffs = {sec: {k: (want[sec][k], got[sec][k]) for k in want[sec] if want[sec][k] != got[sec][k]}
                 for sec in want if isinstance(want[sec], dict)}
        diffs = {k: v for k, v in diffs.items() if v}
        assert not diffs and got["review_transcript"] == want["review_transcript"], diffs

        # other engines keep their own values when switching
        for backend in ("ollama", "transformers", "nllb", "none"):
            c = JobConfig()
            c.translation.backend = backend
            c.translation.model = "" if backend == "none" else f"test-model-{backend}"
            win.apply_config(c)
            g = win.gather_config()
            assert g.translation.backend == backend
            assert g.translation.model == c.translation.model

        win.set_theme("light")
        win.add_paths([str(tmp_path)])  # empty folder: nothing added, no crash
        app.processEvents()
    finally:
        win._closing = True
        win.close()
        win.deleteLater()
        app.processEvents()
