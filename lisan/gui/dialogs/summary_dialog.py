"""SummaryDialog: shown when the queue finishes - what was made and where."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from .. import logic, theme

PATH_ROLE = Qt.ItemDataRole.UserRole


class SummaryDialog(QDialog):
    def __init__(self, results: list[dict], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Job finished")
        self.resize(760, 480)
        done = sum(1 for r in results if r.get("status") == logic.STATUS_DONE)
        failed = sum(1 for r in results if r.get("status") == logic.STATUS_FAILED)
        cancelled = sum(1 for r in results if r.get("status") == logic.STATUS_CANCELLED)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        if failed == 0 and cancelled == 0:
            head = "✓ All done!" if done != 1 else "✓ Done!"
        elif cancelled and not failed:
            head = "The job was cancelled"
        else:
            head = "Finished, with some problems"
        title = QLabel(head)
        title.setObjectName("title")
        lay.addWidget(title)
        parts = [f"{done} finished"]
        if failed:
            parts.append(f"{failed} failed")
        if cancelled:
            parts.append(f"{cancelled} cancelled")
        sub = QLabel(" · ".join(parts) + ". Double-click a file to open it, or select a video and "
                     "click Open folder.")
        sub.setObjectName("hint")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Video / file", "Status"])
        self.tree.setColumnWidth(0, 520)
        c = theme.colors()
        first_dir = ""
        for r in results:
            video = r.get("video", "")
            st = r.get("status", "")
            top = QTreeWidgetItem([Path(video).name or "(unknown)", logic.STATUS_TEXT.get(st, st)])
            top.setToolTip(0, video)
            top.setData(0, PATH_ROLE, r.get("output_dir", ""))
            color = {logic.STATUS_DONE: c["success"], logic.STATUS_FAILED: c["danger"],
                     logic.STATUS_CANCELLED: c["warning"]}.get(st, c["text"])
            top.setForeground(1, QBrush(QColor(color)))
            for f in r.get("files", []):
                ch = QTreeWidgetItem([Path(f).name, ""])
                ch.setToolTip(0, f)
                ch.setData(0, PATH_ROLE, f)
                top.addChild(ch)
            for w in r.get("warnings", []):
                ch = QTreeWidgetItem([f"⚠ {w}", ""])
                ch.setForeground(0, QBrush(QColor(c["warning"])))
                top.addChild(ch)
            if st == logic.STATUS_FAILED and r.get("error"):
                msg = r["error"]
                if r.get("is_oom"):
                    msg = "Out of GPU memory. Try a smaller model or switch the device to CPU."
                ch = QTreeWidgetItem([f"✗ {msg}", ""])
                ch.setForeground(0, QBrush(QColor(c["danger"])))
                ch.setToolTip(0, r.get("error", ""))
                top.addChild(ch)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
            if not first_dir and st == logic.STATUS_DONE and r.get("output_dir"):
                first_dir = r["output_dir"]
        lay.addWidget(self.tree, 1)
        self._first_dir = first_dir

        row = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setObjectName("primaryButton")
        self.open_btn.setToolTip("Open the folder with the results in your file manager.")
        self.open_btn.setEnabled(bool(first_dir))
        close_btn = QPushButton("Close")
        row.addStretch(1)
        row.addWidget(self.open_btn)
        row.addWidget(close_btn)
        lay.addLayout(row)

        self.open_btn.clicked.connect(self._open_folder)
        close_btn.clicked.connect(self.accept)
        self.tree.itemDoubleClicked.connect(self._open_item)
        self.tree.currentItemChanged.connect(lambda *_: self.open_btn.setEnabled(bool(self._selected_dir())))

    def _selected_dir(self) -> str:
        it = self.tree.currentItem()
        if it is None:
            return self._first_dir
        p = it.data(0, PATH_ROLE) or ""
        if p and Path(p).is_file():
            return str(Path(p).parent)
        if not p and it.parent() is not None:
            p = it.parent().data(0, PATH_ROLE) or ""
        return p or ""

    def _open_folder(self) -> None:
        d = self._selected_dir()
        if d:
            QDesktopServices.openUrl(QUrl.fromLocalFile(d))

    def _open_item(self, item: QTreeWidgetItem, _col: int) -> None:
        p = item.data(0, PATH_ROLE) or ""
        if p:
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
