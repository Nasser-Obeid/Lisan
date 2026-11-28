"""DoctorDialog: "Check system…" - runs core.doctor in a thread and shows the results."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from .. import theme
from ..threads import start_thread
from ..widgets.collapsible import CollapsibleSection

SYMBOL = {"ok": "✓", "warn": "⚠", "fail": "✗"}


class DoctorDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Check system")
        self.resize(860, 560)
        self._report_text = ""

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.headline = QLabel("Checking your system…")
        self.headline.setObjectName("title")
        self.headline.setWordWrap(True)
        lay.addWidget(self.headline)
        self.sub = QLabel("This looks for FFmpeg, your graphics card, the AI libraries and Ollama.")
        self.sub.setObjectName("hint")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "Check", "Details", "How to fix"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        self.details = CollapsibleSection("Full report")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMinimumHeight(160)
        dl = QVBoxLayout()
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(self.text)
        self.details.set_content_layout(dl)
        lay.addWidget(self.details)

        row = QHBoxLayout()
        self.copy_btn = QPushButton("Copy report")
        self.copy_btn.setToolTip("Copy the full report, e.g. to paste it into a problem report.")
        self.again_btn = QPushButton("Check again")
        self.close_btn = QPushButton("Close")
        self.close_btn.setDefault(True)
        row.addWidget(self.copy_btn)
        row.addWidget(self.again_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        lay.addLayout(row)

        self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self._report_text))
        self.again_btn.clicked.connect(self.run_check)
        self.close_btn.clicked.connect(self.accept)
        self.run_check()

    def run_check(self) -> None:
        self.again_btn.setEnabled(False)
        self.copy_btn.setEnabled(False)
        self.headline.setText("Checking your system…")
        self.table.setRowCount(0)

        def work():
            from ...core import doctor
            report = doctor.system_report()
            try:
                text = doctor.format_report(report)
            except Exception as e:  # noqa: BLE001
                text = f"(could not format the report: {e})\n\n{report!r}"
            return report, text

        start_thread(work, self._on_report, self._on_error)

    def _on_error(self, tb: str, _exc) -> None:
        self.again_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        self.headline.setText("The system check could not run")
        self.sub.setText("Something is broken in the installation. The details below help when "
                         "you report the problem.")
        self._report_text = tb
        self.text.setPlainText(tb)
        self.details.set_expanded(True)

    def _on_report(self, result) -> None:
        report, text = result
        self.again_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        self._report_text = text or ""
        self.text.setPlainText(self._report_text)
        checks = report.get("checks") if isinstance(report, dict) else None
        if not isinstance(checks, list) or not checks:
            self.table.setVisible(False)
            self.details.set_expanded(True)
            self.headline.setText("System report")
            return
        self.table.setVisible(True)
        c = theme.colors()
        worst = "ok"
        for chk in checks:
            if not isinstance(chk, dict):
                continue
            status = str(chk.get("status", "ok")).lower()
            if status not in SYMBOL:
                status = "warn"
            if status == "fail" or (status == "warn" and worst == "ok"):
                worst = status
            r = self.table.rowCount()
            self.table.insertRow(r)
            sym = QTableWidgetItem(SYMBOL[status])
            sym.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sym.setForeground(QBrush(QColor(theme.status_color(status))))
            self.table.setItem(r, 0, sym)
            self.table.setItem(r, 1, QTableWidgetItem(str(chk.get("check", ""))))
            self.table.setItem(r, 2, QTableWidgetItem(str(chk.get("detail", "") or "")))
            fix = QTableWidgetItem(str(chk.get("fix", "") or "") if status != "ok" else "")
            if status != "ok":
                fix.setForeground(QBrush(QColor(c["text"])))
            self.table.setItem(r, 3, fix)
        self.table.resizeRowsToContents()
        if worst == "ok":
            self.headline.setText("✓ All good! Lisan is ready to go.")
        elif worst == "warn":
            self.headline.setText("⚠ Lisan can run, but some things could be better.")
        else:
            self.headline.setText("✗ Some things need fixing before Lisan can work.")
        self.sub.setText("See “How to fix” for each item marked ⚠ or ✗.")
