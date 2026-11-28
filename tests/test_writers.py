"""Tests for lisan.core.writers."""
from __future__ import annotations

import json

import pytest

from lisan.config import StyleConfig
from lisan.core import writers
from lisan.core.writers import (ass_timestamp, read_srt, srt_timestamp, write_ass, write_json,
                                write_srt, write_vtt)
from lisan.models import Cue

RLM = "\u200f"

CUES = [Cue(1.0, 2.5, "Hello there.", 0), Cue(3.25, 5.0, "Second line\nwith two lines", 1)]


class TestTimestamps:
    @pytest.mark.parametrize("t,expected", [
        (0, "00:00:00,000"), (1.5, "00:00:01,500"), (61.001, "00:01:01,001"),
        (3600 + 62.9995, "01:01:03,000"), (-3, "00:00:00,000"), (float("nan"), "00:00:00,000"),
        (360000.25, "100:00:00,250"),
    ])
    def test_srt(self, t, expected):
        assert srt_timestamp(t) == expected

    @pytest.mark.parametrize("t,expected", [
        (0, "0:00:00.00"), (1.234, "0:00:01.23"), (1.236, "0:00:01.24"), (3723.5, "1:02:03.50"),
        (59.999, "0:01:00.00"), (-1, "0:00:00.00"),
    ])
    def test_ass(self, t, expected):
        assert ass_timestamp(t) == expected


class TestSrt:
    def test_format(self, tmp_path):
        p = tmp_path / "a.srt"
        write_srt(CUES, p)
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        assert b"\r\n" not in raw
        assert raw.decode("utf-8") == ("1\n00:00:01,000 --> 00:00:02,500\nHello there.\n\n"
                                       "2\n00:00:03,250 --> 00:00:05,000\nSecond line\nwith two lines\n")

    def test_rtl_marks_every_line(self, tmp_path):
        p = tmp_path / "ar.srt"
        write_srt([Cue(0, 1, "مرحبا\nكيف حالك؟")], p, rtl=True)
        body = p.read_text(encoding="utf-8").split("\n")
        assert body[2] == RLM + "مرحبا" and body[3] == RLM + "كيف حالك؟"

    def test_no_double_rtl_marks(self, tmp_path):
        p = tmp_path / "ar.srt"
        write_srt([Cue(0, 1, RLM + "مرحبا")], p, rtl=True)
        assert p.read_text(encoding="utf-8").count(RLM) == 1

    def test_empty_cues_skipped_and_renumbered(self, tmp_path):
        p = tmp_path / "a.srt"
        write_srt([Cue(0, 1, "a"), Cue(1, 2, "  "), Cue(2, 3, "b")], p)
        text = p.read_text(encoding="utf-8")
        assert text.startswith("1\n") and "\n2\n00:00:02,000" in text and "3\n" not in text

    def test_blank_lines_inside_text_removed(self, tmp_path):
        p = tmp_path / "a.srt"
        write_srt([Cue(0, 1, "a\n\nb")], p)
        assert read_srt(p)[0].text == "a\nb"

    def test_creates_parent_folder(self, tmp_path):
        p = tmp_path / "sub" / "dir" / "a.srt"
        write_srt(CUES, p)
        assert p.exists()


class TestVtt:
    def test_format_and_escaping(self, tmp_path):
        p = tmp_path / "a.vtt"
        write_vtt([Cue(1.0, 2.0, "Tom & Jerry <3 --> fun")], p)
        text = p.read_text(encoding="utf-8")
        assert text.startswith("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n")
        assert "Tom &amp; Jerry &lt;3" in text and "-->" not in text.split("\n", 3)[3]
        assert not p.read_bytes().startswith(b"\xef\xbb\xbf")

    def test_rtl(self, tmp_path):
        p = tmp_path / "a.vtt"
        write_vtt([Cue(0, 1, "שלום")], p, rtl=True)
        assert RLM + "שלום" in p.read_text(encoding="utf-8")


class TestAss:
    def test_header_and_events(self, tmp_path):
        p = tmp_path / "a.ass"
        write_ass(CUES, p, StyleConfig(), 1280, 720)
        text = p.read_text(encoding="utf-8")
        assert "PlayResX: 1280" in text and "PlayResY: 720" in text
        assert "ScaledBorderAndShadow: yes" in text
        assert "\nStyle: Default," in text and "Style: Secondary" not in text
        assert "Dialogue: 0,0:00:01.00,0:00:02.50,Default,,0,0,0,,Hello there." in text
        assert "Dialogue: 0,0:00:03.25,0:00:05.00,Default,,0,0,0,,Second line\\Nwith two lines" in text

    def test_escaping(self, tmp_path):
        p = tmp_path / "a.ass"
        write_ass([Cue(0, 1, "{\\b1}curly} and C:\\new\\Name")], p, StyleConfig(), 1920, 1080)
        line = [l for l in p.read_text(encoding="utf-8").split("\n") if l.startswith("Dialogue")][0]
        text = line.split(",,0,0,0,,", 1)[1]
        assert "{" not in text.replace("\\{", "") and "}" not in text.replace("\\}", "")
        # No backslash is directly followed by a letter (that would be an override or \N).
        import re
        assert not re.search(r"\\[A-Za-z]", text)

    def test_rtl(self, tmp_path):
        p = tmp_path / "a.ass"
        write_ass([Cue(0, 1, "مرحبا\nبك")], p, StyleConfig(), 1920, 1080, rtl=True)
        assert ",," + RLM + "مرحبا\\N" + RLM + "بك" in p.read_text(encoding="utf-8")

    def test_bilingual_secondary_track(self, tmp_path):
        p = tmp_path / "a.ass"
        primary = [Cue(1.0, 2.0, "مرحبا")]
        secondary = [Cue(1.0, 2.0, "Hello")]
        write_ass(primary, p, StyleConfig(bilingual=True), 1920, 1080, rtl=True, secondary=secondary)
        text = p.read_text(encoding="utf-8")
        assert "\nStyle: Secondary," in text
        assert "Dialogue: 1,0:00:01.00,0:00:02.00,Secondary,,0,0,0,,Hello" in text
        assert RLM + "Hello" not in text

    def test_utf8_without_bom(self, tmp_path):
        p = tmp_path / "a.ass"
        write_ass(CUES, p, StyleConfig(), 1920, 1080)
        assert not p.read_bytes().startswith(b"\xef\xbb\xbf")


class TestJson:
    def test_roundtrip(self, tmp_path):
        p = tmp_path / "a.json"
        write_json(CUES, p)
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["format"] == 1
        assert data["cues"][1] == {"start": 3.25, "end": 5.0, "text": "Second line\nwith two lines",
                                   "sentence_id": 1}

    def test_non_ascii_readable(self, tmp_path):
        p = tmp_path / "a.json"
        write_json([Cue(0, 1, "مرحبا")], p)
        assert "مرحبا" in p.read_text(encoding="utf-8")


class TestReadSrt:
    def test_roundtrip(self, tmp_path):
        p = tmp_path / "a.srt"
        write_srt(CUES, p, rtl=True)
        back = read_srt(p)
        assert [(c.start, c.end, c.text) for c in back] == [(c.start, c.end, c.text) for c in CUES]

    def test_tolerant(self, tmp_path):
        raw = ("\ufeff1\r\n00:00:01,000 --> 00:00:02,000\r\n\u200fFirst\r\n\r\n"
               "00:00:03.5 --> 00:00:04.250 X1:10 X2:20\r\nNo index\r\nsecond line\r\n"
               "3\r\n00:00:05,000-->00:00:06,000\r\n\u200eNo blank line before\r\n\r\n\r\n"
               "4\r\n00:01:00,000 --> 00:01:01,000\r\n42\r\n")
        p = tmp_path / "messy.srt"
        p.write_bytes(raw.encode("utf-8"))
        cues = read_srt(p)
        assert [(c.start, c.end) for c in cues] == [(1.0, 2.0), (3.5, 4.25), (5.0, 6.0), (60.0, 61.0)]
        assert [c.text for c in cues] == ["First", "No index\nsecond line", "No blank line before", "42"]

    def test_utf16_and_cp1252(self, tmp_path):
        p = tmp_path / "u16.srt"
        p.write_bytes("1\n00:00:01,000 --> 00:00:02,000\nÉté\n".encode("utf-16"))
        assert read_srt(p)[0].text == "Été"
        p2 = tmp_path / "cp.srt"
        p2.write_bytes("1\n00:00:01,000 --> 00:00:02,000\nCafé\n".encode("cp1252"))
        assert read_srt(p2)[0].text == "Café"

    def test_empty_file(self, tmp_path):
        p = tmp_path / "e.srt"
        p.write_text("", encoding="utf-8")
        assert read_srt(p) == []

    def test_reads_reference_file(self):
        from pathlib import Path
        ref = Path("/home/claude/reference/Timeline 1.ar.srt")
        if not ref.exists():
            pytest.skip("reference not available")
        cues = read_srt(ref)
        assert len(cues) > 300
        assert all(RLM not in c.text for c in cues)
        assert cues[0].start == pytest.approx(1.03)


def test_module_constants():
    assert writers.RLM == RLM
