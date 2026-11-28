"""Subtitle styles: presets, ASS colour conversion, [V4+ Styles] lines and GUI preview values.

Sizes in ``StyleConfig`` are resolution independent: the font size is a percentage of the video
height, and outline, shadow and box padding are pixels *at 1080p*, scaled with the height. So the
same style looks the same on a 720p, 4K or vertical 1080x1920 video.

ASS notes (libass, which ffmpeg uses to burn subtitles):

* Colours are ``&HAABBGGRR``: blue-green-red order, and alpha 00 = opaque, FF = transparent.
* ``BorderStyle=1`` draws an outline (``OutlineColour``) and a drop shadow (``BackColour``).
* ``BorderStyle=3`` draws an opaque box behind each line instead. libass fills that box with
  ``OutlineColour`` and uses ``Outline`` as the box padding, so the box colour/opacity go there.
* ``Fontsize`` is the font's line height (ascender + descender) in script pixels; with
  ``PlayResX/Y`` equal to the video size, script pixels are video pixels.
"""
from __future__ import annotations

import dataclasses
import re

from ..config import StyleConfig

#: Name -> StyleConfig field overrides. Fields not listed take the StyleConfig defaults, so a
#: preset always produces the same look whatever was selected before (see ``apply_preset``).
PRESETS: dict[str, dict] = {
    "Classic": {
        # White text, black outline and a light shadow: readable on any background.
        "size_pct": 5.2, "primary_color": "#FFFFFF", "outline_color": "#000000",
        "outline_width": 2.5, "shadow": 1.0, "shadow_opacity": 0.6, "background": "none",
        "position": "bottom",
    },
    "YouTube Box": {
        # White on a semi-opaque black box, like YouTube's default captions.
        "size_pct": 4.8, "primary_color": "#FFFFFF", "background": "box", "box_color": "#000000",
        "box_opacity": 0.75, "box_padding": 8.0, "outline_width": 0.0, "shadow": 0.0,
        "position": "bottom",
    },
    "Cinema": {
        # Slightly smaller, off-white, thin outline and a soft wide shadow: unobtrusive.
        "size_pct": 4.6, "primary_color": "#F2F2F2", "outline_color": "#101010",
        "outline_width": 1.5, "shadow": 2.5, "shadow_color": "#000000", "shadow_opacity": 0.45,
        "background": "none", "position": "bottom", "margin_v_pct": 7.0,
    },
    "Bold Yellow": {
        # Classic DVD look: bold yellow with a strong outline.
        "size_pct": 5.4, "bold": True, "primary_color": "#FFE135", "outline_color": "#000000",
        "outline_width": 3.0, "shadow": 1.5, "shadow_opacity": 0.7, "background": "none",
        "position": "bottom",
    },
    "Shorts / Reels": {
        # Vertical video: large bold text in the middle of the frame, away from the platform's
        # own buttons and captions at the bottom. Percentages are of the (tall) height.
        "size_pct": 3.9, "bold": True, "primary_color": "#FFFFFF", "outline_color": "#000000",
        "outline_width": 5.0, "shadow": 2.0, "shadow_opacity": 0.5, "background": "none",
        "position": "middle", "margin_h_pct": 10.0, "secondary_size_pct": 2.9,
    },
}

#: Suggested segmentation settings that go well with a preset (the GUI may offer to apply them).
PRESET_HINTS: dict[str, dict] = {
    "Shorts / Reels": {"max_chars_per_line": 26, "max_lines": 2},
}

#: StyleConfig fields that make up the "look" and are reset by apply_preset. Font, font file and
#: the bilingual switch are user choices (fonts matter for script coverage) and are kept.
_LOOK_FIELDS = ("size_pct", "bold", "italic", "primary_color", "outline_color", "outline_width",
                "shadow", "shadow_color", "shadow_opacity", "background", "box_color",
                "box_opacity", "box_padding", "position", "margin_v_pct", "margin_h_pct",
                "secondary_size_pct", "secondary_color")

ALIGNMENT = {"bottom": 2, "middle": 5, "top": 8}
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
#: libass scales a font so that ascender+descender equals Fontsize. For common UI fonts
#: (Arial, Roboto, Noto) that is ~1.12-1.17 em, so Qt's em-based pixel size is Fontsize / 1.15.
_ASS_TO_EM = 1.15


def apply_preset(style: StyleConfig, name: str) -> StyleConfig:
    """Return a copy of ``style`` with preset ``name`` applied.

    Look fields are reset to their defaults first, then the preset's overrides are applied, so
    switching from "YouTube Box" to "Classic" really removes the box. Unknown names (e.g.
    "Custom") only change ``preset``.
    """
    if name not in PRESETS:
        return dataclasses.replace(style, preset=name)
    defaults = StyleConfig()
    changes = {f: getattr(defaults, f) for f in _LOOK_FIELDS}
    changes.update(PRESETS[name])
    changes["preset"] = name
    return dataclasses.replace(style, **changes)


def parse_hex(hex_rgb: str) -> tuple[int, int, int]:
    """"#RRGGBB" / "RRGGBB" / "#RGB" -> (r, g, b). Invalid input falls back to white, so a typo
    in a settings file can never make burning fail."""
    m = _HEX_RE.match((hex_rgb or "").strip())
    if not m:
        return (255, 255, 255)
    h = m.group(1)
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _alpha(opacity: float) -> int:
    """Opacity 0..1 -> ASS alpha byte (00 = opaque)."""
    try:
        o = float(opacity)
    except (TypeError, ValueError):
        o = 1.0
    o = min(1.0, max(0.0, o))
    return int(round((1.0 - o) * 255))


def ass_color(hex_rgb: str, opacity: float = 1.0) -> str:
    """"#RRGGBB" plus opacity -> "&HAABBGGRR" (ASS alpha 00 = opaque)."""
    r, g, b = parse_hex(hex_rgb)
    return f"&H{_alpha(opacity):02X}{b:02X}{g:02X}{r:02X}"


def scaled(px_at_1080: float, height: int) -> float:
    """A size defined at 1080p, scaled to ``height``."""
    return float(px_at_1080) * float(height) / 1080.0


def _fmt(x: float) -> str:
    """Compact number for style lines ("2.5", "3", never "2.5000001")."""
    v = round(float(x), 2)
    return str(int(v)) if v == int(v) else f"{v:g}"


def _metrics(style: StyleConfig, width: int, height: int) -> dict:
    """All pixel values for one video size (shared by ass_style_line and preview_params)."""
    fs = max(1.0, style.size_pct / 100.0 * height)
    sfs = max(1.0, style.secondary_size_pct / 100.0 * height)
    box = (style.background or "none").lower() == "box"
    border = scaled(style.box_padding if box else style.outline_width, height)
    shadow = scaled(style.shadow, height)
    margin_v = style.margin_v_pct / 100.0 * height
    margin_h = style.margin_h_pct / 100.0 * width
    position = style.position if style.position in ALIGNMENT else "bottom"
    # The secondary (bilingual) track sits beside a block reserved for two primary lines, so it
    # never jumps when the primary cue changes between one and two lines and never collides.
    gap = 0.35 * sfs
    block = 2 * fs + 2 * border + gap
    if position == "bottom":
        sec_align, sec_margin = 2, margin_v + block                 # above the primary
    elif position == "top":
        sec_align, sec_margin = 8, margin_v + block                 # below the primary
    else:
        # Middle: the primary block is centred, its top edge is at h/2 - fs - border. Put the
        # secondary's bottom edge just above it, i.e. bottom-aligned with a large margin.
        sec_align, sec_margin = 2, height / 2.0 + fs + border + gap
    return {"fs": fs, "sfs": sfs, "box": box, "border": border, "shadow": shadow,
            "margin_v": margin_v, "margin_h": margin_h, "align": ALIGNMENT[position],
            "position": position, "sec_align": sec_align, "sec_margin": sec_margin}


STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
                "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
                "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")


def ass_style_line(name: str, style: StyleConfig, width: int, height: int,
                   secondary: bool = False) -> str:
    """One "Style:" line for the [V4+ Styles] section (format: ``STYLE_FORMAT``).

    ``secondary=True`` produces the smaller bilingual style placed above the primary text
    (below it when the primary is at the top).
    """
    m = _metrics(style, width, height)
    font = (style.font or "Arial").replace(",", " ")
    color = style.secondary_color if secondary else style.primary_color
    primary = ass_color(color, 1.0)
    if m["box"]:
        border_style = 3
        outline_c = ass_color(style.box_color, style.box_opacity)     # libass box fill
        back_c = ass_color(style.shadow_color, style.shadow_opacity)
    else:
        border_style = 1
        outline_c = ass_color(style.outline_color, 1.0)
        back_c = ass_color(style.shadow_color, style.shadow_opacity)
    size = m["sfs"] if secondary else m["fs"]
    border = m["border"] * (m["sfs"] / m["fs"] if secondary and not m["box"] else 1.0)
    shadow = m["shadow"] * (m["sfs"] / m["fs"] if secondary else 1.0)
    align = m["sec_align"] if secondary else m["align"]
    margin_v = m["sec_margin"] if secondary else m["margin_v"]
    fields = [name, font, _fmt(round(size)), primary, primary, outline_c, back_c,
              "-1" if style.bold else "0", "-1" if style.italic else "0", "0", "0", "100", "100",
              "0", "0", str(border_style), _fmt(border), _fmt(shadow), str(align),
              str(int(round(m["margin_h"]))), str(int(round(m["margin_h"]))),
              str(int(round(margin_v))), "1"]
    return "Style: " + ",".join(fields)


def _qt(hex_rgb: str, opacity: float = 1.0) -> tuple[str, tuple[int, int, int, int]]:
    r, g, b = parse_hex(hex_rgb)
    a = 255 - _alpha(opacity)
    return f"#{a:02X}{r:02X}{g:02X}{b:02X}", (r, g, b, a)


def preview_params(style: StyleConfig, width: int, height: int) -> dict:
    """Pixel sizes and Qt-friendly colours for a live preview of ``width`` x ``height`` pixels.

    Pass the size of the preview canvas (the video frame as drawn on screen): every value is
    computed exactly like the burned ASS, so the preview matches the result at any zoom.

    Keys:
      font_family, bold, italic
      font_px            ASS Fontsize (line height) in pixels
      qt_pixel_size      value for QFont.setPixelSize (em size, ~ font_px / 1.15)
      line_height_px     distance between baselines of two lines (~ font_px)
      text_color         "#AARRGGBB" (QColor accepts it), text_rgba (r, g, b, a) 0-255
      outline_px         outline radius: draw the text path with a pen of width 2*outline_px
      outline_color, outline_rgba
      shadow_px          shadow offset (down and right)
      shadow_color, shadow_rgba
      box                True if a background box is drawn (then outline is not drawn)
      box_padding_px, box_color, box_rgba
      position           "bottom" | "middle" | "top";  ass_alignment 2 | 5 | 8
      margin_v_px        distance from the bottom (or top) edge to the text block
      margin_h_px        left and right margins (maximum text width = width - 2*margin_h_px)
      secondary_font_px, secondary_qt_pixel_size, secondary_color, secondary_rgba,
      secondary_alignment, secondary_margin_v_px, secondary_outline_px
    """
    m = _metrics(style, width, height)
    text_c, text_rgba = _qt(style.primary_color)
    out_c, out_rgba = _qt(style.outline_color)
    sh_c, sh_rgba = _qt(style.shadow_color, style.shadow_opacity)
    box_c, box_rgba = _qt(style.box_color, style.box_opacity)
    sec_c, sec_rgba = _qt(style.secondary_color)
    ratio = m["sfs"] / m["fs"]
    return {
        "font_family": style.font or "Arial",
        "bold": bool(style.bold), "italic": bool(style.italic),
        "font_px": float(round(m["fs"])),
        "qt_pixel_size": max(1, int(round(round(m["fs"]) / _ASS_TO_EM))),
        "line_height_px": float(round(m["fs"])),
        "text_color": text_c, "text_rgba": text_rgba,
        "outline_px": 0.0 if m["box"] else m["border"],
        "outline_color": out_c, "outline_rgba": out_rgba,
        "shadow_px": m["shadow"], "shadow_color": sh_c, "shadow_rgba": sh_rgba,
        "box": m["box"], "box_padding_px": m["border"] if m["box"] else 0.0,
        "box_color": box_c, "box_rgba": box_rgba,
        "position": m["position"], "ass_alignment": m["align"],
        "margin_v_px": m["margin_v"], "margin_h_px": m["margin_h"],
        "secondary_font_px": float(round(m["sfs"])),
        "secondary_qt_pixel_size": max(1, int(round(round(m["sfs"]) / _ASS_TO_EM))),
        "secondary_color": sec_c, "secondary_rgba": sec_rgba,
        "secondary_alignment": m["sec_align"], "secondary_margin_v_px": m["sec_margin"],
        "secondary_outline_px": 0.0 if m["box"] else m["border"] * ratio,
    }
