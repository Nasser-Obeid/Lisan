"""TranscriptReviewDialog: fix the transcript before it is translated."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from ...models import Sentence, Transcript, Word
from .. import theme
from ..logic import format_time

COL_START, COL_END, COL_TEXT = 0, 1, 2


def _fallback_retime(new_text: str, start: float, end: float) -> list[Word]:
    tokens = new_text.split()
    if not tokens:
        return []
    span = max(0.01, end - start)
    total = sum(max(1, len(t)) for t in tokens)
    out, t = [], start
    for tok in tokens:
        d = span * max(1, len(tok)) / total
        out.append(Word(text=tok, start=t, end=t + d))
        t += d
    return out


def retime(sentence: Sentence, new_text: str) -> list[Word]:
    try:
        from ...core.segment import retime_edited_sentence
        words = retime_edited_sentence(list(sentence.words), new_text, sentence.start, sentence.end)
        if words:
            return list(words)
    except Exception:
        pass
    return _fallback_retime(new_text, sentence.start, sentence.end)


class TranscriptReviewDialog(QDialog):
    def __init__(self, transcript: Transcript, video: str, parent=None) -> None:
        super().__init__(parent)
        self.transcript = transcript
        self._cancel_confirmed = False
        self.setWindowTitle(f"Review transcript - {Path(video).name}")
        self.setModal(True)
        self.resize(900, 620)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        title = QLabel("Check the transcript before it is translated")
        title.setObjectName("title")
        lay.addWidget(title)
        info = QLabel("Double-click a line to fix misheard words or names. Timings are kept "
                      "automatically. Clear a line completely to remove it. Nothing is translated "
                      "until you click Continue.")
        info.setObjectName("hint")
        info.setWordWrap(True)
        lay.addWidget(info)

        frow = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find text…")
        self.find.setClearButtonEnabled(True)
        self.find.setToolTip("Type a word to jump to the lines that contain it. Press Enter for the next one.")
        self.find_next = QPushButton("Next")
        self.find_next.setToolTip("Go to the next line that contains the text.")
        self.find_status = QLabel("")
        self.find_status.setObjectName("hint")
        frow.addWidget(self.find, 1)
        frow.addWidget(self.find_next)
        frow.addWidget(self.find_status)
        lay.addLayout(frow)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start", "End", "Text"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QAbstractItemView.EditTrigger.AnyKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(COL_START, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(COL_END, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(COL_TEXT, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        self._original: list[str] = []
        self.table.blockSignals(True)
        for s in transcript.sentences:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for col, text in ((COL_START, format_time(s.start)), (COL_END, format_time(s.end))):
                it = QTableWidgetItem(text)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                it.setForeground(QBrush(QColor(theme.colors()["muted"])))
                self.table.setItem(r, col, it)
            it = QTableWidgetItem(s.text)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            if s.edited:
                f = it.font()
                f.setItalic(True)
                it.setFont(f)
            self.table.setItem(r, COL_TEXT, it)
            self._original.append(s.text)
        self.table.blockSignals(False)
        self.table.resizeRowsToContents()

        self.count_label = QLabel()
        self.count_label.setObjectName("hint")
        self._update_count()

        buttons = QDialogButtonBox()
        self.btn_continue = buttons.addButton("Continue", QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_cancel = buttons.addButton("Cancel job", QDialogButtonBox.ButtonRole.RejectRole)
        self.btn_continue.setObjectName("primaryButton")
        # No default button: QLineEdit (the Find box, as its tooltip suggests) and the table pass
        # Enter on to the dialog, which would click a default/auto-default button and start
        # translating (or ask to cancel) by accident. Continue/Cancel need a real click.
        for b in (self.btn_continue, self.btn_cancel, self.find_next):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.btn_continue.setToolTip("Use this transcript and continue with translation.")
        self.btn_cancel.setToolTip("Stop the whole job. The transcript stays saved.")
        bottom = QHBoxLayout()
        bottom.addWidget(self.count_label, 1)
        bottom.addWidget(buttons)
        lay.addLayout(bottom)

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.table.itemChanged.connect(self._on_item_changed)
        self.find.textChanged.connect(lambda _t: self._find(from_start=True))
        self.find.returnPressed.connect(lambda: self._find(from_start=False))
        self.find_next.clicked.connect(lambda: self._find(from_start=False))
        self._find_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        self._find_shortcut.activated.connect(lambda: self.find.setFocus())

    # ------------------------------------------------------------------ edits
    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != COL_TEXT:
            return
        r = item.row()
        changed = r < len(self._original) and item.text().strip() != self._original[r].strip()
        f: QFont = item.font()
        f.setBold(changed)
        self.table.blockSignals(True)
        item.setFont(f)
        if changed:
            item.setForeground(QBrush(QColor(theme.colors()["accent"])))
        else:
            item.setData(Qt.ItemDataRole.ForegroundRole, None)
        self.table.blockSignals(False)
        self._update_count()

    def _edited_rows(self) -> list[int]:
        out = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, COL_TEXT)
            if it is not None and it.text().strip() != self._original[r].strip():
                out.append(r)
        return out

    def _update_count(self) -> None:
        n = len(self._edited_rows())
        total = self.table.rowCount()
        self.count_label.setText(f"{total} sentences · {n} edited")

    # ------------------------------------------------------------------ find
    def _find(self, from_start: bool) -> None:
        needle = self.find.text().strip().lower()
        if not needle:
            self.find_status.setText("")
            return
        rows = [r for r in range(self.table.rowCount())
                if needle in (self.table.item(r, COL_TEXT).text().lower())]
        if not rows:
            self.find_status.setText("No matches")
            return
        cur = self.table.currentRow()
        nxt = rows[0]
        if not from_start:
            later = [r for r in rows if r > cur]
            nxt = later[0] if later else rows[0]
        self.table.setCurrentCell(nxt, COL_TEXT)
        self.table.scrollToItem(self.table.item(nxt, COL_TEXT),
                                QAbstractItemView.ScrollHint.PositionAtCenter)
        self.find_status.setText(f"{rows.index(nxt) + 1} of {len(rows)}")

    # ------------------------------------------------------------------ result
    def reject(self) -> None:
        if not self._cancel_confirmed:
            ans = QMessageBox.question(
                self, "Cancel the job?",
                "Stop the whole job now? Videos that are already finished keep their subtitles.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
            self._cancel_confirmed = True
        super().reject()

    def edited_transcript(self) -> Transcript:
        """Apply the edits to the transcript (in place) and return it."""
        keep: list[Sentence] = []
        for r, s in enumerate(self.transcript.sentences):
            it = self.table.item(r, COL_TEXT)
            new = it.text().strip() if it is not None else s.text
            if new == s.text.strip():
                keep.append(s)
                continue
            if not new:
                continue   # the user cleared the line: drop the sentence
            s.words = retime(s, new)
            s.text = new
            s.edited = True
            s.chunks = []
            keep.append(s)
        self.transcript.sentences = keep
        return self.transcript
