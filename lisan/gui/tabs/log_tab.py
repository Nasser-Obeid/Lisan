"""Tab 5: "Log" - everything that happened, with timestamps and colours."""
from __future__ import annotations

import html
import time
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from .. import theme

MAX_BLOCKS = 5000


class LogTab(QWidget):
    attention = Signal(str)   # emitted with the level for warnings and errors

    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(MAX_BLOCKS)
        self.view.setUndoRedoEnabled(False)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.view.setToolTip("A detailed record of what Lisan did. If something goes wrong, "
                             "copy this and include it in your problem report.")
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.copy_btn = QPushButton("Copy log")
        self.copy_btn.setToolTip("Copy the whole log to the clipboard.")
        self.save_btn = QPushButton("Save log…")
        self.save_btn.setToolTip("Save the log as a text file.")
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Empty the log window.")
        row.addWidget(self.copy_btn)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        row.addWidget(self.clear_btn)
        lay.addLayout(row)
        self.copy_btn.clicked.connect(self._copy)
        self.save_btn.clicked.connect(self._save)
        self.clear_btn.clicked.connect(self.view.clear)

    def log(self, message: str, level: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        c = theme.colors()
        color = {"warning": c["warning"], "error": c["danger"], "success": c["success"],
                 "debug": c["muted"]}.get(level, c["text"])
        prefix = {"warning": "⚠ ", "error": "✗ ", "success": "✓ "}.get(level, "")
        for i, line in enumerate(str(message).splitlines() or [""]):
            stamp = ts if i == 0 else " " * len(ts)
            safe = html.escape(line).replace("  ", "&nbsp;&nbsp;")
            self.view.appendHtml(
                f'<span style="color:{c["muted"]}">{stamp}</span>&nbsp;&nbsp;'
                f'<span style="color:{color}">{html.escape(prefix) if i == 0 else ""}{safe}</span>')
        self.view.moveCursor(QTextCursor.MoveOperation.End)
        self.view.ensureCursorVisible()
        if level in ("warning", "error"):
            self.attention.emit(level)

    def text(self) -> str:
        return self.view.toPlainText()

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.text())

    def _save(self) -> None:
        start = str(Path(self.state.get("last_folder", "") or Path.home()) / "lisan-log.txt")
        path, _ = QFileDialog.getSaveFileName(self, "Save log", start, "Text files (*.txt);;All files (*)")
        if path:
            try:
                Path(path).write_text(self.text(), encoding="utf-8")
            except OSError as e:
                self.log(f"Could not save the log: {e}", "error")
