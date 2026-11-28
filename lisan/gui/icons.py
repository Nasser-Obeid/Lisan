"""Application icon and small painted icons. Needs a QGuiApplication to exist first."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPixmap

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"

_ICON: Optional[QIcon] = None


def _painted(size: int) -> QPixmap:
    """A rounded square with a gradient and the letter lam (ل)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    m = max(1.0, size * 0.04)
    rect = QRectF(m, m, size - 2 * m, size - 2 * m)
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor("#5b8cff"))
    grad.setColorAt(1.0, QColor("#7b4dff"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(grad))
    radius = size * 0.22
    p.drawRoundedRect(rect, radius, radius)
    # subtitle bar
    bar = QRectF(size * 0.2, size * 0.74, size * 0.6, max(1.0, size * 0.07))
    p.setBrush(QColor(255, 255, 255, 150))
    p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
    font = QFont()
    font.setPixelSize(max(8, int(size * 0.58)))
    font.setBold(True)
    p.setFont(font)
    p.setPen(QPen(QColor("#ffffff")))
    p.drawText(QRectF(0, -size * 0.06, size, size * 0.86), Qt.AlignmentFlag.AlignCenter, "ل")
    p.end()
    return pm


def app_icon() -> QIcon:
    """The Lisan icon: assets/lisan.png when present, otherwise a painted fallback."""
    global _ICON
    if _ICON is not None:
        return _ICON
    icon = QIcon()
    for name in ("lisan.png", "lisan_256.png"):
        f = ASSETS_DIR / name
        if f.is_file():
            pm = QPixmap(str(f))
            if not pm.isNull():
                icon.addPixmap(pm)
    if icon.isNull():
        for s in (16, 24, 32, 48, 64, 128, 256):
            icon.addPixmap(_painted(s))
    _ICON = icon
    return icon


def swatch_icon(color: str, size: int = 16, border: str = "#808080") -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(border), 1))
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 3, 3)
    p.end()
    return QIcon(pm)


def dot_pixmap(color: str, size: int = 10) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(0, 0, size, size))
    p.end()
    return pm
