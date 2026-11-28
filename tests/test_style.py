"""Tests for lisan.core.style."""
from __future__ import annotations

import dataclasses

import pytest

from lisan.config import StyleConfig
from lisan.core.style import (PRESETS, STYLE_FORMAT, apply_preset, ass_color, ass_style_line,
                              preview_params, scaled)

FIELDS = [f.strip() for f in STYLE_FORMAT.split(":", 1)[1].split(",")]


def parse(line: str) -> dict:
    assert line.startswith("Style: ")
    values = line[len("Style: "):].split(",")
    assert len(values) == len(FIELDS) == 23
    return dict(zip(FIELDS, values))


class TestColor:
    @pytest.mark.parametrize("hex_rgb,opacity,expected", [
        ("#FFFFFF", 1.0, "&H00FFFFFF"),
        ("#FF8000", 1.0, "&H000080FF"),       # BGR order
        ("#000000", 0.0, "&HFF000000"),       # fully transparent
        ("#000000", 0.65, "&H59000000"),      # (1 - 0.65) * 255 = 89 = 0x59
        ("12ab34", 1.0, "&H0034AB12"),
        ("#fff", 0.5, "&H80FFFFFF"),
    ])
    def test_values(self, hex_rgb, opacity, expected):
        assert ass_color(hex_rgb, opacity) == expected

    def test_invalid_falls_back_to_white(self):
        assert ass_color("not a colour") == "&H00FFFFFF"

    def test_opacity_clamped(self):
        assert ass_color("#000000", 2.0) == "&H00000000"
        assert ass_color("#000000", -1.0) == "&HFF000000"


def test_scaled():
    assert scaled(2.5, 1080) == pytest.approx(2.5)
    assert scaled(2.5, 2160) == pytest.approx(5.0)
    assert scaled(6, 720) == pytest.approx(4.0)


class TestPresets:
    def test_required_presets_exist(self):
        for name in ("Classic", "YouTube Box", "Cinema", "Bold Yellow", "Shorts / Reels"):
            assert name in PRESETS

    def test_presets_only_use_real_fields(self):
        names = {f.name for f in dataclasses.fields(StyleConfig)}
        for overrides in PRESETS.values():
            assert set(overrides) <= names

    def test_apply_resets_look(self):
        boxed = apply_preset(StyleConfig(), "YouTube Box")
        assert boxed.background == "box" and boxed.preset == "YouTube Box"
        classic = apply_preset(boxed, "Classic")
        assert classic.background == "none" and classic.outline_width > 0

    def test_apply_keeps_user_choices(self):
        s = StyleConfig(font="Noto Naskh Arabic", font_file="/fonts/a.ttf", bilingual=True)
        out = apply_preset(s, "Bold Yellow")
        assert (out.font, out.font_file, out.bilingual) == ("Noto Naskh Arabic", "/fonts/a.ttf", True)
        assert out.bold and out.primary_color.upper() != "#FFFFFF"
        assert s.bold is False                                   # input untouched

    def test_unknown_preset(self):
        s = StyleConfig(primary_color="#123456")
        out = apply_preset(s, "Custom")
        assert out.preset == "Custom" and out.primary_color == "#123456"

    def test_shorts_is_middle_and_bold(self):
        s = apply_preset(StyleConfig(), "Shorts / Reels")
        assert s.position == "middle" and s.bold


class TestStyleLine:
    def test_classic_outline(self):
        d = parse(ass_style_line("Default", StyleConfig(), 1920, 1080))
        assert d["Name"] == "Default" and d["Fontname"] == "Arial"
        assert d["Fontsize"] == str(round(1080 * 0.052))
        assert d["PrimaryColour"] == "&H00FFFFFF"
        assert d["BorderStyle"] == "1" and d["Outline"] == "2.5" and d["Shadow"] == "1"
        assert d["OutlineColour"] == "&H00000000"
        assert d["BackColour"] == ass_color("#000000", 0.6)
        assert d["Alignment"] == "2"
        assert d["MarginV"] == str(round(1080 * 0.06))
        assert d["MarginL"] == d["MarginR"] == str(round(1920 * 0.08))
        assert d["Bold"] == "0"

    def test_box_uses_outline_colour_for_the_box(self):
        s = apply_preset(StyleConfig(), "YouTube Box")
        d = parse(ass_style_line("Default", s, 1920, 1080))
        assert d["BorderStyle"] == "3"
        assert d["OutlineColour"] == ass_color(s.box_color, s.box_opacity)
        assert float(d["Outline"]) == pytest.approx(s.box_padding)

    def test_scales_with_height(self):
        a = parse(ass_style_line("Default", StyleConfig(), 1920, 1080))
        b = parse(ass_style_line("Default", StyleConfig(), 3840, 2160))
        assert int(b["Fontsize"]) == pytest.approx(2 * int(a["Fontsize"]), abs=1)
        assert float(b["Outline"]) == pytest.approx(2 * float(a["Outline"]))

    @pytest.mark.parametrize("position,align", [("bottom", "2"), ("middle", "5"), ("top", "8")])
    def test_alignment(self, position, align):
        d = parse(ass_style_line("Default", StyleConfig(position=position), 1920, 1080))
        assert d["Alignment"] == align

    def test_bold_flag(self):
        d = parse(ass_style_line("Default", StyleConfig(bold=True, italic=True), 1920, 1080))
        assert d["Bold"] == "-1" and d["Italic"] == "-1"

    def test_secondary_above_primary(self):
        s = StyleConfig(bilingual=True)
        p = parse(ass_style_line("Default", s, 1920, 1080))
        q = parse(ass_style_line("Secondary", s, 1920, 1080, secondary=True))
        assert q["Name"] == "Secondary"
        assert int(q["Fontsize"]) < int(p["Fontsize"])
        assert q["PrimaryColour"] == ass_color(s.secondary_color)
        assert q["Alignment"] == "2"
        # Its bottom edge clears two primary lines.
        assert int(q["MarginV"]) >= int(p["MarginV"]) + 2 * int(p["Fontsize"])

    def test_secondary_below_top_primary(self):
        s = StyleConfig(position="top")
        q = parse(ass_style_line("Secondary", s, 1920, 1080, secondary=True))
        assert q["Alignment"] == "8"

    def test_font_name_with_comma_is_safe(self):
        d = parse(ass_style_line("Default", StyleConfig(font="Foo, Bar"), 1920, 1080))
        assert d["Fontname"] == "Foo  Bar"


class TestPreview:
    def test_matches_ass_values(self):
        s = StyleConfig()
        pp = preview_params(s, 1920, 1080)
        d = parse(ass_style_line("Default", s, 1920, 1080))
        assert pp["font_px"] == float(d["Fontsize"])
        assert pp["outline_px"] == pytest.approx(float(d["Outline"]))
        assert pp["margin_v_px"] == pytest.approx(float(d["MarginV"]), abs=0.5)
        assert pp["ass_alignment"] == 2 and pp["position"] == "bottom"
        assert pp["text_color"] == "#FFFFFFFF" and pp["text_rgba"] == (255, 255, 255, 255)
        assert pp["shadow_rgba"][3] == round(0.6 * 255)
        assert 0 < pp["qt_pixel_size"] < pp["font_px"]

    def test_box(self):
        s = apply_preset(StyleConfig(), "YouTube Box")
        pp = preview_params(s, 640, 360)
        assert pp["box"] is True and pp["outline_px"] == 0.0
        assert pp["box_padding_px"] == pytest.approx(s.box_padding / 3)
        assert pp["box_color"] == "#BF000000"                  # 0.75 opacity

    def test_preview_scales_with_canvas(self):
        big = preview_params(StyleConfig(), 1920, 1080)
        small = preview_params(StyleConfig(), 960, 540)
        assert small["font_px"] == pytest.approx(big["font_px"] / 2, abs=1)
        assert small["margin_h_px"] == pytest.approx(big["margin_h_px"] / 2)

    def test_secondary_keys(self):
        pp = preview_params(StyleConfig(bilingual=True), 1920, 1080)
        for k in ("secondary_font_px", "secondary_color", "secondary_rgba", "secondary_margin_v_px",
                  "secondary_alignment", "secondary_qt_pixel_size"):
            assert k in pp
