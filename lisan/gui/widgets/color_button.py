"""A button that shows a colour swatch and opens a colour picker."""
from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QPushButton

from ..icons import swatch_icon


def normalize_hex(value: str, fallback: str = "#FFFFFF") -> str:
    c = QColor(value or "")
    if not c.isValid():
        c = QColor(fallback)
    return c.name(QColor.NameFormat.HexRgb).upper()


class ColorButton(QPushButton):
    color_changed = Signal(str)

    def __init__(self, color: str = "#FFFFFF", title: str = "Choose a colour", parent=None) -> None:
        super().__init__(parent)
        self._title = title
        self._color = normalize_hex(color)
        self.setIconSize(QSize(18, 18))
        self.setMinimumWidth(110)
        self.clicked.connect(self._pick)
        self._refresh()

    def color(self) -> str:
        return self._color

    def set_color(self, color: str, emit: bool = False) -> None:
        new = normalize_hex(color, self._color)
        changed = new != self._color
        self._color = new
        self._refresh()
        if emit and changed:
            self.color_changed.emit(self._color)

    def _refresh(self) -> None:
        self.setIcon(swatch_icon(self._color, 18))
        self.setText(self._color)

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self.window(), self._title)
        if c.isValid():
            self.set_color(c.name(QColor.NameFormat.HexRgb), emit=True)
