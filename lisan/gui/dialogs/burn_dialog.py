"""BurnDialog: "Burn an existing .srt into a video…"."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QVBoxLayout)

from ...config import JobConfig
from ...progress import CallbackReporter, CancelToken
from ..logic import media_filter
from ..threads import start_thread


class BurnDialog(QDialog):
    def __init__(self, cfg: JobConfig, state: dict, video: str = "", parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.state = state
        self._token: CancelToken | None = None
        self._running = False
        self._result_path = ""
        self.setWindowTitle("Burn an existing .srt into a video")
        self.resize(640, 300)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel("Draw an existing subtitle file permanently into a video. The look comes "
                       "from the Subtitle Style tab and the encoder from the Timing tab.")
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        f = QFormLayout()
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        vrow = QHBoxLayout()
        self.video = QLineEdit(video)
        self.video.setPlaceholderText("Choose a video…")
        vb = QPushButton("Browse…")
        vrow.addWidget(self.video, 1)
        vrow.addWidget(vb)
        f.addRow("Video", vrow)
        srow = QHBoxLayout()
        self.srt = QLineEdit()
        self.srt.setPlaceholderText("Choose a subtitle file (.srt)…")
        sb = QPushButton("Browse…")
        srow.addWidget(self.srt, 1)
        srow.addWidget(sb)
        f.addRow("Subtitles", srow)
        lay.addLayout(f)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        lay.addWidget(self.progress)
        lay.addWidget(self.status)
        lay.addStretch(1)

        row = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setVisible(False)
        self.start_btn = QPushButton("▶ Burn")
        self.start_btn.setObjectName("primaryButton")
        self.cancel_btn = QPushButton("■ Cancel")
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setEnabled(False)
        self.close_btn = QPushButton("Close")
        row.addWidget(self.open_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.start_btn)
        row.addWidget(self.close_btn)
        lay.addLayout(row)

        vb.clicked.connect(self._pick_video)
        sb.clicked.connect(self._pick_srt)
        self.start_btn.clicked.connect(self._start)
        self.cancel_btn.clicked.connect(self._cancel)
        self.close_btn.clicked.connect(self.reject)
        self.open_btn.clicked.connect(self._open_folder)

    def _start_dir(self) -> str:
        return self.state.get("last_folder", "") or str(Path.home())

    def _pick_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a video", self._start_dir(), media_filter())
        if path:
            self.video.setText(path)
            self.state["last_folder"] = str(Path(path).parent)
            guess = Path(path).with_suffix(".srt")
            if not self.srt.text().strip() and guess.is_file():
                self.srt.setText(str(guess))

    def _pick_srt(self) -> None:
        start = str(Path(self.video.text()).parent) if self.video.text().strip() else self._start_dir()
        path, _ = QFileDialog.getOpenFileName(self, "Choose a subtitle file", start,
                                              "Subtitle files (*.srt);;All files (*)")
        if path:
            self.srt.setText(path)

    def _start(self) -> None:
        video, srt = self.video.text().strip(), self.srt.text().strip()
        if not video or not Path(video).is_file():
            QMessageBox.warning(self, "Choose a video", "Please choose the video to burn the subtitles into.")
            return
        if not srt or not Path(srt).is_file():
            QMessageBox.warning(self, "Choose a subtitle file", "Please choose an existing .srt file.")
            return
        self._token = CancelToken()
        token, cfg = self._token, self.cfg
        self._running = True
        self._result_path = ""
        self.open_btn.setVisible(False)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setValue(0)
        self.status.setText("Starting…")

        def work(emit):
            from ...core.pipeline import burn_existing
            return burn_existing(video, srt, cfg, CallbackReporter(emit), token)

        start_thread(work, self._done, self._failed, self._event, pass_emit=True)

    def _event(self, kind: str, p) -> None:
        p = p or {}
        if kind == "progress":
            self.progress.setValue(int(float(p.get("fraction", 0.0)) * 1000))
            msg = p.get("message") or ""
            if msg:
                self.status.setText(f"Burning… {msg}")
        elif kind == "stage":
            self.status.setText(str(p.get("name", "")))
        elif kind == "log" and p.get("level") in ("warning", "error"):
            self.status.setText(str(p.get("message", "")))

    def _finish(self) -> None:
        self._running = False
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

    def _done(self, out_path) -> None:
        self._finish()
        self.progress.setValue(1000)
        self._result_path = str(out_path or "")
        self.status.setText(f"Done ✓  Saved as {self._result_path}" if self._result_path else "Done ✓")
        self.open_btn.setVisible(bool(self._result_path))

    def _failed(self, tb: str, exc) -> None:
        self._finish()
        if self._token is not None and self._token.cancelled:
            self.status.setText("Cancelled.")
            return
        self.status.setText("Failed ✗")
        box = QMessageBox(QMessageBox.Icon.Critical, "Burning failed",
                          f"The subtitles could not be burned in:\n\n{exc}", parent=self)
        box.setDetailedText(tb)
        box.exec()

    def _cancel(self) -> None:
        if self._token is not None:
            self._token.cancel()
        self.status.setText("Cancelling…")
        self.cancel_btn.setEnabled(False)

    def _open_folder(self) -> None:
        if self._result_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._result_path).parent)))

    def reject(self) -> None:
        # Close button, Esc and the window's X all end up here (QDialog.closeEvent calls reject).
        if self._running:
            ans = QMessageBox.question(self, "Stop burning?", "Burning is still running. Stop it?",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                       QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
            self._cancel()
        super().reject()
