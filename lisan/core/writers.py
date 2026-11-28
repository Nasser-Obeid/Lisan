"""Subtitle file writers (SRT, WebVTT, ASS, JSON) and a tolerant SRT reader.

All files are UTF-8 without a BOM and with "\\n" line endings on every platform (so files are
byte-identical between Windows and Linux; every player and editor reads them).

Right-to-left languages: when ``rtl=True`` every line is prefixed with U+200F (RIGHT-TO-LEFT
MARK). Without it, a line that starts or ends with a neutral character (punctuation, digits)
is laid out left-to-right by many players, and "?" or "." appear on the wrong side.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, Optional

from ..config import StyleConfig
from ..models import Cue
from .segment import strip_bidi
from .style import STYLE_FORMAT, ass_style_line

RLM = "‏"


# ------------------------------------------------------------------------------- timestamps
def _ms(t: float) -> int:
    try:
        v = float(t)
    except (TypeError, ValueError):
        return 0
    if v != v or v < 0:
        return 0
    return int(round(v * 1000))


def srt_timestamp(t: float) -> str:
    """Seconds -> "HH:MM:SS,mmm" (negative/NaN clamp to 0)."""
    ms = _ms(t)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def vtt_timestamp(t: float) -> str:
    """Seconds -> "HH:MM:SS.mmm"."""
    return srt_timestamp(t).replace(",", ".")


def ass_timestamp(t: float) -> str:
    """Seconds -> "H:MM:SS.cc" (ASS uses centiseconds)."""
    cs = int(round(_ms(t) / 10.0))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


# ------------------------------------------------------------------------------- helpers
def _lines(text: str, rtl: bool) -> list[str]:
    """Cue text -> non-empty display lines (a blank line would end an SRT/VTT cue early)."""
    lines = [l.strip() for l in strip_bidi(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = [l for l in lines if l]
    if rtl:
        lines = [RLM + l for l in lines]
    return lines


def _write(path, content: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def _valid(cues: Iterable[Cue]) -> list[Cue]:
    return [c for c in cues if c.text and c.text.strip()]


# ------------------------------------------------------------------------------- SRT / VTT
def write_srt(cues, path, rtl: bool = False) -> None:
    """Write SubRip. Cues with empty text are skipped and the numbering stays consecutive."""
    blocks = []
    for i, c in enumerate(_valid(cues), 1):
        lines = _lines(c.text, rtl)
        if not lines:
            continue
        blocks.append(f"{len(blocks) + 1}\n{srt_timestamp(c.start)} --> {srt_timestamp(c.end)}\n"
                      + "\n".join(lines) + "\n")
    _write(path, "\n".join(blocks))


def _vtt_escape(line: str) -> str:
    # WebVTT cue text must escape "&" and "<"; ">" for symmetry; "-->" is not allowed at all.
    return line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("--&gt;", "→")


def write_vtt(cues, path, rtl: bool = False) -> None:
    """Write WebVTT (HTML players, YouTube upload)."""
    parts = ["WEBVTT", ""]
    for c in _valid(cues):
        lines = _lines(c.text, rtl)
        if not lines:
            continue
        parts.append(f"{vtt_timestamp(c.start)} --> {vtt_timestamp(c.end)}")
        parts.extend(_vtt_escape(l) for l in lines)
        parts.append("")
    _write(path, "\n".join(parts))


# ------------------------------------------------------------------------------- ASS
def ass_escape(line: str) -> str:
    """Make plain text safe as ASS event text.

    * "{" and "}" start/end override blocks: written as "\\{" and "\\}" (libass shows them as
      literal braces).
    * A backslash followed by a letter would be read as an override or a line break ("\\N",
      "\\n", "\\h"): a WORD JOINER (U+2060, invisible) is inserted after every backslash.
    """
    line = line.replace("\\", "\\⁠")
    return line.replace("{", "\\{").replace("}", "\\}")


def _ass_text(text: str, rtl: bool) -> str:
    return "\\N".join(ass_escape(l) for l in _lines(text, rtl))


def write_ass(cues, path, style: StyleConfig, width: int, height: int, rtl: bool = False,
              secondary: Optional[list[Cue]] = None, secondary_rtl: bool = False) -> None:
    """Write Advanced SubStation Alpha for burning with libass.

    ``PlayResX/Y`` equal the video size, so style sizes are exact pixels. ``secondary`` cues (the
    original language in bilingual mode) are written on layer 1 with the smaller "Secondary"
    style, which style.py positions next to the primary block. ``rtl`` applies to the primary
    cues; ``secondary_rtl`` to the secondary ones (e.g. an Arabic source under English).
    """
    width = max(16, int(width or 1920))
    height = max(16, int(height or 1080))
    head = [
        "[Script Info]",
        "; Script generated by Lisan",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: None",
        "",
        "[V4+ Styles]",
        STYLE_FORMAT,
        ass_style_line("Default", style, width, height),
    ]
    if secondary:
        head.append(ass_style_line("Secondary", style, width, height, secondary=True))
    head += ["", "[Events]",
             "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    events = []
    for c in _valid(cues):
        t = _ass_text(c.text, rtl)
        if t:
            events.append(f"Dialogue: 0,{ass_timestamp(c.start)},{ass_timestamp(c.end)},"
                          f"Default,,0,0,0,,{t}")
    for c in _valid(secondary or []):
        t = _ass_text(c.text, secondary_rtl)
        if t:
            events.append(f"Dialogue: 1,{ass_timestamp(c.start)},{ass_timestamp(c.end)},"
                          f"Secondary,,0,0,0,,{t}")
    _write(path, "\n".join(head + events) + "\n")


# ------------------------------------------------------------------------------- JSON
def write_json(cues, path) -> None:
    """Write ``{"format": 1, "cues": [{start, end, text, sentence_id}, ...]}`` (UTF-8, readable)."""
    data = {"format": 1, "cues": [c.to_dict() for c in cues]}
    _write(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


# ------------------------------------------------------------------------------- reading
_TS = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[,.:](\d{1,3}))?"
_TIME_LINE = re.compile(r"^\s*" + _TS + r"\s*-+>\s*" + _TS + r"(?:\s+.*)?$")


def _seconds(h, m, s, frac) -> float:
    ms = int((frac or "0").ljust(3, "0")[:3])
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + ms / 1000.0


def _decode(raw: bytes) -> str:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_srt(path) -> list[Cue]:
    """Read an SRT file tolerantly.

    Accepts a UTF-8 BOM (or UTF-16, or legacy cp1252), CRLF/CR line endings, missing index
    lines, missing blank lines between cues, "." or "," before the milliseconds, and position
    suffixes after the timestamps. RLM/LRM and other bidi marks are removed from the text.
    """
    text = _decode(Path(path).read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    cur: Optional[list] = None          # [start, end, lines]

    def close() -> None:
        if cur is None:
            return
        lines = list(cur[2])
        while lines and not lines[-1].strip():
            lines.pop()
        body = "\n".join(strip_bidi(l).rstrip() for l in lines).strip("\n")
        cues.append(Cue(start=cur[0], end=max(cur[0], cur[1]), text=body))

    for line in text.split("\n"):
        m = _TIME_LINE.match(line)
        if m:
            if cur is not None:
                # A number on the line right before the timestamp is the new cue's index, not
                # part of the previous cue's text (also in files without blank lines).
                if cur[2] and cur[2][-1].strip().isdigit():
                    cur[2].pop()
                close()
            g = m.groups()
            cur = [_seconds(*g[0:4]), _seconds(*g[4:8]), []]
            continue
        if cur is None:
            continue                     # index line or junk before the first timestamp
        if not line.strip():
            cur[2].append("")
            continue
        cur[2].append(line)
    close()
    # Blank lines inside a cue only separate cues; a trailing index line of the next cue was
    # already removed. Remove internal empty lines that may remain.
    for c in cues:
        c.text = "\n".join(l for l in c.text.split("\n") if l.strip())
    return [c for c in cues if c.text]
