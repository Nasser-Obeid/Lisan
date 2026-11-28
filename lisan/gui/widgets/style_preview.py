"""Live subtitle style preview.

Paints a video frame (or a neutral 16:9 gradient) scaled to fit, then draws two sample lines
with the current StyleConfig, the way libass would render the ASS style: pixel values are
defined for the video's resolution and scaled by preview_height / video_height.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...config import StyleConfig


_preview_params_broken = False


def _num(d: dict, keys: tuple[str, ...], fallback: float) -> float:
    for k in keys:
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            return float(v)
    return fallback


def style_metrics(style: StyleConfig, vw: int, vh: int) -> dict[str, float]:
    """Pixel sizes for a ``vw`` x ``vh`` video. Uses core.style.preview_params when available
    and falls back to our own computation from StyleConfig for any missing key."""
    k = vh / 1080.0
    own = {
        "font_px": style.size_pct / 100.0 * vh,
        "secondary_font_px": style.secondary_size_pct / 100.0 * vh,
        "outline_px": style.outline_width * k,
        "shadow_px": style.shadow * k,
        "box_padding_px": style.box_padding * k,
        "margin_v_px": style.margin_v_pct / 100.0 * vh,
        "margin_h_px": style.margin_h_pct / 100.0 * vw,
    }
    pp: dict = {}
    global _preview_params_broken
    if not _preview_params_broken:
        try:
            from ...core.style import preview_params  # lazy: engine module may be missing/broken
        except Exception:
            _preview_params_broken = True   # don't re-import a broken module on every change
        else:
            try:
                res = preview_params(style, vw, vh)
                if isinstance(res, dict):
                    pp = res
            except Exception:
                pp = {}
    return {
        # qt_pixel_size is the ASS font size converted to a QFont pixel size, so the preview
        # matches what libass burns into the video.
        "font_px": _num(pp, ("qt_pixel_size", "font_px", "font_size_px", "font_size", "fontsize"), own["font_px"]),
        "secondary_font_px": _num(pp, ("secondary_qt_pixel_size", "secondary_font_px", "secondary_font_size", "secondary_size_px"),
                                  own["secondary_font_px"]),
        "outline_px": _num(pp, ("outline_px", "outline", "outline_width"), own["outline_px"]),
        "shadow_px": _num(pp, ("shadow_px", "shadow", "shadow_offset"), own["shadow_px"]),
        "box_padding_px": _num(pp, ("box_padding_px", "box_padding", "padding"), own["box_padding_px"]),
        "margin_v_px": _num(pp, ("margin_v_px", "margin_v", "marginv"), own["margin_v_px"]),
        "margin_h_px": _num(pp, ("margin_h_px", "margin_h", "marginl", "margin_l"), own["margin_h_px"]),
    }


def _qcolor(hex_rgb: str, alpha: float = 1.0) -> QColor:
    c = QColor(hex_rgb or "#FFFFFF")
    if not c.isValid():
        c = QColor("#FFFFFF")
    c.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return c


class StylePreview(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip("A live preview of your subtitle style. Select a video in the list "
                        "to preview on a real frame from it.")
        self._style = StyleConfig()
        self._text = "This is how your subtitles will look\nYou can change the font and colours"
        self._secondary = ""
        self._pixmap: Optional[QPixmap] = None
        self._vw, self._vh = 1920, 1080
        self._family_override = ""
        self._metrics = style_metrics(self._style, self._vw, self._vh)

    # ------------------------------------------------------------------ API
    def sizeHint(self) -> QSize:
        return QSize(480, 270)

    def set_style(self, style: StyleConfig, family_override: str = "") -> None:
        self._style = style
        self._family_override = family_override
        self._metrics = style_metrics(style, self._vw, self._vh)
        self.update()

    def set_text(self, text: str, secondary: str = "", rtl: bool = False) -> None:
        self._text = text
        self._secondary = secondary
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        self.update()

    def set_frame(self, pixmap: Optional[QPixmap], width: int = 0, height: int = 0) -> None:
        if pixmap is not None and pixmap.isNull():
            pixmap = None
        self._pixmap = pixmap
        if pixmap is not None:
            self._vw = width or pixmap.width() or 1920
            self._vh = height or pixmap.height() or 1080
        else:
            self._vw, self._vh = 1920, 1080
        self._metrics = style_metrics(self._style, self._vw, self._vh)
        self.update()

    # ------------------------------------------------------------------ painting
    def _font(self, px: float) -> QFont:
        s = self._style
        f = QFont(self._family_override or s.font or "Arial")
        f.setPixelSize(max(1, int(round(px))))
        f.setBold(bool(s.bold))
        f.setItalic(bool(s.italic))
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return f

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), self.palette().window())

        vw, vh = max(1, self._vw), max(1, self._vh)
        W, H = max(1, self.width()), max(1, self.height())
        scale = min(W / vw, H / vh)
        rw, rh = vw * scale, vh * scale
        frame = QRectF((W - rw) / 2.0, (H - rh) / 2.0, rw, rh)

        if self._pixmap is not None:
            p.drawPixmap(frame, self._pixmap, QRectF(self._pixmap.rect()))
        else:
            g = QLinearGradient(frame.topLeft(), frame.bottomRight())
            g.setColorAt(0.0, QColor("#4a5a70"))
            g.setColorAt(0.55, QColor("#2b3544"))
            g.setColorAt(1.0, QColor("#1b2029"))
            p.fillRect(frame, QBrush(g))
            hint_font = QFont(self.font())
            hint_font.setPixelSize(max(9, int(rh * 0.045)))
            p.setFont(hint_font)
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(frame.adjusted(8, 8, -8, -8),
                       Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter,
                       "Select a video in the list to preview on a real frame")

        p.setClipRect(frame)
        k = rh / vh
        self._draw_subtitles(p, frame, k)
        p.end()

    def _draw_subtitles(self, p: QPainter, frame: QRectF, k: float) -> None:
        s = self._style
        m = self._metrics
        lines = [ln for ln in (self._text or "").split("\n") if ln.strip()][:3]
        if not lines:
            return
        main_font = self._font(m["font_px"] * k)
        main_fm = QFontMetricsF(main_font)
        blocks: list[tuple[str, QFont, QFontMetricsF, QColor]] = []
        if s.bilingual and self._secondary.strip():
            sec_font = self._font(m["secondary_font_px"] * k)
            blocks.append((self._secondary.split("\n")[0], sec_font, QFontMetricsF(sec_font),
                           _qcolor(s.secondary_color)))
        for ln in lines:
            blocks.append((ln, main_font, main_fm, _qcolor(s.primary_color)))

        total_h = sum(fm.height() for _, _, fm, _ in blocks)
        margin_v = m["margin_v_px"] * k
        if s.position == "top":
            y = frame.top() + margin_v
        elif s.position == "middle":
            y = frame.center().y() - total_h / 2.0
        else:
            y = frame.bottom() - margin_v - total_h

        outline = m["outline_px"] * k
        shadow = m["shadow_px"] * k
        pad = m["box_padding_px"] * k
        boxed = s.background == "box"
        shadow_col = _qcolor(s.shadow_color, s.shadow_opacity)
        outline_col = _qcolor(s.outline_color)
        box_col = _qcolor(s.box_color, s.box_opacity)
        for text, font, fm, color in blocks:
            width = fm.horizontalAdvance(text)
            x = frame.center().x() - width / 2.0
            baseline = y + fm.ascent()
            path = QPainterPath()
            path.addText(QPointF(x, baseline), font, text)

            if boxed:
                box = QRectF(x - pad, y - pad * 0.35, width + 2 * pad, fm.height() + pad * 0.7)
                radius = max(1.0, min(pad, box.height() * 0.25))
                p.setPen(Qt.PenStyle.NoPen)
                if shadow > 0.05:
                    p.setBrush(QBrush(shadow_col))
                    p.drawRoundedRect(box.translated(shadow, shadow), radius, radius)
                p.setBrush(QBrush(box_col))
                p.drawRoundedRect(box, radius, radius)
            else:
                if shadow > 0.05:
                    sp = path.translated(shadow, shadow)
                    if outline > 0.05:
                        pen = QPen(shadow_col)
                        pen.setWidthF(outline * 2)
                        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        p.strokePath(sp, pen)
                    p.fillPath(sp, QBrush(shadow_col))
                if outline > 0.05:
                    pen = QPen(outline_col)
                    pen.setWidthF(outline * 2)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.strokePath(path, pen)
            p.fillPath(path, QBrush(color))
            y += fm.height()
