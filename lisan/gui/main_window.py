"""Lisan main window: video queue on the left, settings tabs on the right, controls at the bottom."""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QByteArray, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QDesktopServices, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QMainWindow, QMessageBox, QProgressBar,
                               QPushButton, QSplitter, QSystemTrayIcon, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..config import JobConfig, resolve_output_dir, settings_path, user_config_dir
from . import logic, theme
from .icons import app_icon
from .state import save_state
from .tabs.log_tab import LogTab
from .tabs.models_tab import ModelsTab
from .tabs.output_tab import OutputTab
from .tabs.style_tab import StyleTab
from .tabs.timing_tab import TimingTab
from .threads import start_thread, wait_all
from .widgets.drop_zone import DropZone, local_paths_from_mime

WINDOW_TITLE = "Lisan - AI Subtitles & Translation"
ISSUES_URL = "https://github.com/Nasser-Obeid/Lisan/issues"
README_URL = "https://github.com/Nasser-Obeid/Lisan#readme"
REPO_ROOT = Path(__file__).resolve().parents[2]

OOM_MESSAGE = ("Your GPU ran out of memory. Try a smaller model, close other GPU apps (editors, "
               "games, browsers), or switch device to CPU.")

PATH_ROLE = Qt.ItemDataRole.UserRole
COL_NAME, COL_DURATION, COL_STATUS = 0, 1, 2


@dataclass
class QueueEntry:
    path: str
    item: QTreeWidgetItem
    status: str = logic.STATUS_WAITING
    duration: float = 0.0
    width: int = 0
    height: int = 0
    output_dir: str = ""
    info: dict = field(default_factory=dict)


class MainWindow(QMainWindow):
    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._entries: dict[str, QueueEntry] = {}
        self._runner = None
        self._finished_runner = None
        self._run_paths: list[str] = []
        self._cur: dict = {}
        self._frame_cache: dict[str, tuple[str, int, int]] = {}
        self._frame_request = 0
        self._tmpdir: Optional[str] = None
        self._tray: Optional[QSystemTrayIcon] = None
        self._burn_dialog = None
        self._starting = False
        self._closing = False
        self._fatal_shown = False

        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(880, 580)

        self._build_tabs()
        self._build_central()
        self._build_menus()
        self._load_settings()
        self._restore_geometry()
        self._update_queue_buttons()
        self.log(f"{APP_NAME} {__version__} ready. Add videos to begin.", "info")

        if self.models_tab.backend() == "ollama":
            QTimer.singleShot(700, self.models_tab.check_ollama)

    # ================================================================== UI construction
    def _build_tabs(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        self.output_tab = OutputTab(self.state)
        self.models_tab = ModelsTab(self.state)
        self.style_tab = StyleTab(self.state)
        self.timing_tab = TimingTab(self.state)
        self.log_tab = LogTab(self.state)
        self.tabs.addTab(self.output_tab, "Languages & Output")
        self.tabs.addTab(self.models_tab, "Models")
        self.tabs.addTab(self.style_tab, "Subtitle Style")
        self.tabs.addTab(self.timing_tab, "Timing")
        self._log_index = self.tabs.addTab(self.log_tab, "Log")
        self.tabs.setTabToolTip(0, "Choose languages and what to create.")
        self.tabs.setTabToolTip(1, "Choose the AI models for speech recognition and translation.")
        self.tabs.setTabToolTip(2, "How burned-in subtitles look.")
        self.tabs.setTabToolTip(3, "Advanced: subtitle timing and video encoding.")
        self.tabs.setTabToolTip(4, "What Lisan is doing, in detail.")

        self.output_tab.targets_changed.connect(self._on_languages_changed)
        self.output_tab.spoken_changed.connect(self._on_languages_changed)
        self.log_tab.attention.connect(self._on_log_attention)
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _build_central(self) -> None:
        # ---------------------------------------------------------------- left: videos
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(12, 12, 6, 6)
        lv.setSpacing(8)
        title = QLabel("Videos")
        title.setObjectName("panelTitle")
        lv.addWidget(title)
        self.drop_zone = DropZone()
        self.drop_zone.clicked.connect(self.browse_videos)
        self.drop_zone.paths_dropped.connect(self.add_paths)
        lv.addWidget(self.drop_zone)

        self.queue = QTreeWidget()
        self.queue.setHeaderLabels(["Name", "Duration", "Status"])
        self.queue.setRootIsDecorated(False)
        self.queue.setUniformRowHeights(True)
        self.queue.setAlternatingRowColors(True)
        self.queue.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue.setToolTip("Your videos, processed from top to bottom. Select one to use it as "
                              "the Subtitle Style preview. Double-click a finished one to open its folder.")
        hh = self.queue.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(COL_DURATION, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(COL_STATUS, 150)
        lv.addWidget(self.queue, 1)

        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setToolTip("Remove the selected videos from the list (the files are not deleted).")
        self.clear_btn = QPushButton("Clear finished")
        self.clear_btn.setToolTip("Remove every finished video from the list.")
        self.open_btn = QPushButton("Open output folder")
        self.open_btn.setToolTip("Open the folder with the results of the selected finished video.")
        brow.addWidget(self.remove_btn)
        brow.addWidget(self.clear_btn)
        brow.addStretch(1)
        brow.addWidget(self.open_btn)
        lv.addLayout(brow)

        self.queue.itemSelectionChanged.connect(self._on_queue_selection)
        self.queue.itemDoubleClicked.connect(self._on_queue_double_click)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear_finished)
        self.open_btn.clicked.connect(self.open_selected_output)
        del_action = QAction("Remove", self.queue)
        del_action.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
        del_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        del_action.triggered.connect(self.remove_selected)
        self.queue.addAction(del_action)

        # ---------------------------------------------------------------- right: tabs
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 12, 12, 6)
        rv.addWidget(self.tabs)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setChildrenCollapsible(False)
        left.setMinimumWidth(300)
        right.setMinimumWidth(520)
        self.splitter.setSizes([370, 780])

        # ---------------------------------------------------------------- bottom bar
        bar = QFrame()
        bar.setObjectName("bottomBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(10)
        prog = QVBoxLayout()
        prog.setSpacing(4)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setToolTip("Overall progress of the whole queue.")
        self.stage_label = QLabel("Ready.")
        self.stage_label.setObjectName("stageLabel")
        prog.addWidget(self.progress)
        prog.addWidget(self.stage_label)
        bl.addLayout(prog, 1)
        self.check_btn = QPushButton("Check system")
        self.check_btn.setToolTip("Check that FFmpeg, your graphics card and the AI engines are set "
                                  "up correctly.")
        self.cancel_btn = QPushButton("■ Cancel")
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setToolTip("Stop the current video and the rest of the queue. Finished "
                                   "videos keep their results.")
        self.start_btn = QPushButton("▶ Start")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.setToolTip("Create subtitles for every waiting video in the list (Ctrl+Enter).")
        self.start_btn.setMinimumWidth(140)
        bl.addWidget(self.check_btn)
        bl.addWidget(self.cancel_btn)
        bl.addWidget(self.start_btn)
        self.check_btn.clicked.connect(self.show_doctor)
        self.cancel_btn.clicked.connect(self.cancel_job)
        self.start_btn.clicked.connect(self.start_job)

        central = QWidget()
        cv = QVBoxLayout(central)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self.splitter, 1)
        cv.addWidget(bar)
        self.setCentralWidget(central)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&File")
        a = m_file.addAction("Add videos...")
        a.setShortcut(QKeySequence(QKeySequence.StandardKey.Open))
        a.triggered.connect(self.browse_videos)
        m_file.addSeparator()
        m_file.addAction("Load job preset...").triggered.connect(self.load_preset)
        m_file.addAction("Save job preset...").triggered.connect(self.save_preset)
        m_file.addSeparator()
        a = m_file.addAction("Quit")
        a.setShortcut(QKeySequence(QKeySequence.StandardKey.Quit))
        a.setMenuRole(QAction.MenuRole.QuitRole)
        a.triggered.connect(self.close)

        m_view = mb.addMenu("&View")
        grp = QActionGroup(self)
        grp.setExclusive(True)
        self.act_dark = m_view.addAction("Dark theme")
        self.act_light = m_view.addAction("Light theme")
        for act, name in ((self.act_dark, "dark"), (self.act_light, "light")):
            act.setCheckable(True)
            grp.addAction(act)
            act.triggered.connect(lambda _c=False, n=name: self.set_theme(n))
        (self.act_light if self.state.get("theme") == "light" else self.act_dark).setChecked(True)

        m_tools = mb.addMenu("&Tools")
        m_tools.addAction("Burn an existing .srt into a video...").triggered.connect(self.show_burn_dialog)
        m_tools.addAction("Check system...").triggered.connect(self.show_doctor)
        m_tools.addSeparator()
        m_tools.addAction("Open settings folder").triggered.connect(
            lambda: self._open_path(str(user_config_dir())))

        m_help = mb.addMenu("&Help")
        m_help.addAction("Quick start guide").triggered.connect(self.show_quick_start)
        m_help.addAction("Report a problem").triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl(ISSUES_URL)))
        m_help.addSeparator()
        a = m_help.addAction("About")
        a.setMenuRole(QAction.MenuRole.AboutRole)
        a.triggered.connect(self.show_about)

        start = QAction("Start", self)
        start.setShortcuts([QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")])
        start.triggered.connect(self.start_job)
        self.addAction(start)

    # ================================================================== settings
    def gather_config(self) -> JobConfig:
        cfg = JobConfig()
        self.output_tab.gather(cfg)
        self.models_tab.gather(cfg)
        self.style_tab.gather(cfg)
        self.timing_tab.gather(cfg)
        return cfg

    def apply_config(self, cfg: JobConfig) -> None:
        self.output_tab.apply(cfg)
        self.models_tab.apply(cfg)
        self.style_tab.apply(cfg)
        self.timing_tab.apply(cfg)
        self._on_languages_changed()

    def _load_settings(self) -> None:
        cfg = JobConfig()
        p = settings_path()
        if p.is_file():
            try:
                cfg = JobConfig.load(p)
            except Exception as e:  # noqa: BLE001
                self.log(f"Could not read your saved settings ({e}); using defaults.", "warning")
        try:
            self.apply_config(cfg)
        except Exception as e:  # noqa: BLE001 - never refuse to start over a bad settings file
            self.log(f"Some saved settings could not be applied ({e}); using defaults.", "warning")
            self.apply_config(JobConfig())

    def save_settings(self) -> None:
        try:
            self.gather_config().save(settings_path())
        except Exception as e:  # noqa: BLE001
            self.log(f"Could not save settings: {e}", "warning")
        self._save_gui_state()

    def _save_gui_state(self) -> None:
        try:
            self.state["geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.state["splitter"] = bytes(self.splitter.saveState().toBase64()).decode("ascii")
            self.state["tab"] = int(self.tabs.currentIndex())
            self.state["engine_memory"] = self.models_tab.engine_memory()
        except Exception:
            pass
        save_state(self.state)

    def _restore_geometry(self) -> None:
        restored = False
        g = self.state.get("geometry") or ""
        if g:
            try:
                restored = bool(self.restoreGeometry(QByteArray.fromBase64(g.encode("ascii"))))
            except Exception:
                restored = False
        if not restored:
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                w = min(1150, max(880, avail.width() - 40))
                h = min(780, max(580, avail.height() - 40))
                self.resize(w, h)
                self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
            else:
                self.resize(1150, 780)
        s = self.state.get("splitter") or ""
        if s:
            try:
                self.splitter.restoreState(QByteArray.fromBase64(s.encode("ascii")))
            except Exception:
                pass
        tab = int(self.state.get("tab", 0) or 0)
        if 0 <= tab < self.tabs.count() and tab != self._log_index:
            self.tabs.setCurrentIndex(tab)

    def load_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load job preset", self._last_folder(),
                                              "Lisan job presets (*.json);;All files (*)")
        if not path:
            return
        try:
            self.apply_config(JobConfig.load(path))
            self.log(f"Loaded job preset {Path(path).name}", "success")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Could not load the preset",
                                f"This file isn't a valid Lisan job preset:\n\n{e}")

    def save_preset(self) -> None:
        start = str(Path(self._last_folder()) / "My preset.json")
        path, _ = QFileDialog.getSaveFileName(self, "Save job preset", start,
                                              "Lisan job presets (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            self.gather_config().save(path)
            self.state["last_folder"] = str(Path(path).parent)
            self.log(f"Saved job preset {Path(path).name}", "success")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Could not save the preset", str(e))

    # ================================================================== cross-tab updates
    def _on_languages_changed(self, *_a) -> None:
        self.style_tab.set_languages(self.output_tab.targets(), self.output_tab.spoken_code())

    def _on_log_attention(self, level: str) -> None:
        if self.tabs.currentIndex() != self._log_index:
            self.tabs.setTabText(self._log_index, "Log ●")

    def _on_tab_changed(self, index: int) -> None:
        if index == self._log_index:
            self.tabs.setTabText(self._log_index, "Log")

    def set_theme(self, name: str) -> None:
        app = QApplication.instance()
        if app is not None:
            theme.apply_theme(app, name)
        self.state["theme"] = name
        self._refresh_queue_colors()

    def log(self, message: str, level: str = "info") -> None:
        self.log_tab.log(message, level)

    # ================================================================== queue
    def _last_folder(self) -> str:
        d = self.state.get("last_folder") or ""
        return d if d and Path(d).is_dir() else str(Path.home())

    def browse_videos(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos", self._last_folder(), logic.media_filter())
        if paths:
            self.add_paths(paths)

    @Slot(list)
    def add_paths(self, paths: list) -> None:
        media, skipped = logic.collect_media([str(p) for p in paths])
        added: list[str] = []
        for p in media:
            key = os.path.normcase(os.path.abspath(p))
            if any(os.path.normcase(os.path.abspath(e)) == key for e in self._entries):
                continue
            item = QTreeWidgetItem([Path(p).name, "", logic.STATUS_TEXT[logic.STATUS_WAITING]])
            item.setData(COL_NAME, PATH_ROLE, p)
            item.setToolTip(COL_NAME, p)
            if logic.is_audio(p):
                item.setText(COL_NAME, f"♪ {Path(p).name}")
            self.queue.addTopLevelItem(item)
            self._entries[p] = QueueEntry(path=p, item=item)
            added.append(p)
            if self._runner is not None:
                self._runner.add_video(p)
                self._run_paths.append(p)
        if added:
            self.state["last_folder"] = str(Path(added[-1]).parent)
            n = len(added)
            self.log(f"Added {n} file{'s' if n != 1 else ''}"
                     + (" (they will be processed after the current ones)" if self._runner else ""), "info")
            self._probe_durations(added)
            if not self.queue.selectedItems():
                self.queue.setCurrentItem(self._entries[added[0]].item)
        if skipped:
            self.log(f"Skipped {skipped} file{'s' if skipped != 1 else ''} that aren't video or audio.",
                     "warning")
        if not added and not skipped and media:
            self.log("Those files are already in the list.", "info")
        self._update_queue_buttons()

    def _probe_durations(self, paths: list[str]) -> None:
        def work(emit):
            try:
                from ..core.audio import probe
            except Exception:
                return
            for p in paths:
                try:
                    info = probe(p) or {}
                    emit("probed", {"path": p, "info": dict(info)})
                except Exception:
                    continue

        def on_event(kind, payload):
            if kind != "probed":
                return
            entry = self._entries.get(payload.get("path"))
            if entry is None:
                return
            info = payload.get("info") or {}
            try:
                entry.duration = float(info.get("duration") or 0.0)
                entry.width = int(info.get("width") or 0)
                entry.height = int(info.get("height") or 0)
            except (TypeError, ValueError):
                return
            entry.item.setText(COL_DURATION, logic.format_duration(entry.duration))

        start_thread(work, on_event=on_event, pass_emit=True)

    def _entry_for(self, item: Optional[QTreeWidgetItem]) -> Optional[QueueEntry]:
        if item is None:
            return None
        return self._entries.get(item.data(COL_NAME, PATH_ROLE))

    def _selected_entries(self) -> list[QueueEntry]:
        return [e for e in (self._entry_for(it) for it in self.queue.selectedItems()) if e is not None]

    def _set_status(self, entry: QueueEntry, status: str, text: str = "") -> None:
        entry.status = status
        entry.item.setText(COL_STATUS, text or logic.STATUS_TEXT.get(status, status))
        entry.item.setToolTip(COL_STATUS, entry.info.get("error", "") if status == logic.STATUS_FAILED else "")
        self._color_entry(entry)

    def _color_entry(self, entry: QueueEntry) -> None:
        c = theme.colors()
        color = {logic.STATUS_DONE: c["success"], logic.STATUS_FAILED: c["danger"],
                 logic.STATUS_CANCELLED: c["warning"], logic.STATUS_RUNNING: c["accent"],
                 logic.STATUS_REVIEW: c["accent"]}.get(entry.status, c["muted"])
        entry.item.setForeground(COL_STATUS, QBrush(QColor(color)))

    def _refresh_queue_colors(self) -> None:
        for e in self._entries.values():
            self._color_entry(e)

    def _update_queue_buttons(self) -> None:
        sel = self._selected_entries()
        self.remove_btn.setEnabled(bool(sel))
        self.clear_btn.setEnabled(any(e.status == logic.STATUS_DONE for e in self._entries.values()))
        self.open_btn.setEnabled(len(sel) == 1 and sel[0].status == logic.STATUS_DONE)

    def _on_queue_selection(self) -> None:
        self._update_queue_buttons()
        sel = self._selected_entries()
        if sel:
            self._load_preview_frame(sel[0])

    def _on_queue_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        e = self._entry_for(item)
        if e is not None and e.status == logic.STATUS_DONE:
            self._open_output(e)

    def remove_selected(self) -> None:
        cur_idx = int(self._cur.get("index", -1))
        busy = []
        for e in self._selected_entries():
            if e.status in (logic.STATUS_RUNNING, logic.STATUS_REVIEW):
                busy.append(e)
                continue
            if self._runner is not None and e.path in self._run_paths:
                if not self._runner.remove_pending(e.path, cur_idx):
                    if e.status == logic.STATUS_WAITING:
                        busy.append(e)
                        continue
                else:
                    self._run_paths.remove(e.path)
            idx = self.queue.indexOfTopLevelItem(e.item)
            if idx >= 0:
                self.queue.takeTopLevelItem(idx)
            self._entries.pop(e.path, None)
        if busy:
            QMessageBox.information(self, "Video in progress",
                                    "A video that is being processed can't be removed. Click "
                                    "Cancel first if you want to stop it.")
        self._update_queue_buttons()

    def clear_finished(self) -> None:
        for e in [e for e in self._entries.values() if e.status == logic.STATUS_DONE]:
            idx = self.queue.indexOfTopLevelItem(e.item)
            if idx >= 0:
                self.queue.takeTopLevelItem(idx)
            self._entries.pop(e.path, None)
            if e.path in self._run_paths:
                self._run_paths.remove(e.path)
        self._update_queue_buttons()

    def open_selected_output(self) -> None:
        sel = self._selected_entries()
        if sel:
            self._open_output(sel[0])

    def _open_output(self, e: QueueEntry) -> None:
        d = e.output_dir
        if not d:
            try:
                d = str(resolve_output_dir(e.path, self.gather_config().output))
            except Exception:
                d = str(Path(e.path).parent)
        if not Path(d).exists():
            d = str(Path(e.path).parent)
        self._open_path(d)

    def _open_path(self, path: str) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.log(f"Could not open {path}", "warning")

    # ================================================================== preview frame
    def _load_preview_frame(self, e: QueueEntry) -> None:
        if not logic.is_video(e.path):
            self.style_tab.set_frame(None)
            return
        cached = self._frame_cache.get(e.path)
        if cached and Path(cached[0]).is_file():
            self.style_tab.set_frame(QPixmap(cached[0]), cached[1], cached[2])
            return
        self._frame_request += 1
        req = self._frame_request
        if self._tmpdir is None:
            self._tmpdir = tempfile.mkdtemp(prefix="lisan-preview-")
        png = os.path.join(self._tmpdir, f"frame_{len(self._frame_cache)}_{req}.png")
        video, known = e.path, (e.duration, e.width, e.height)

        def work():
            from ..core.audio import grab_frame, probe
            dur, w, h = known
            if not dur or not w:
                info = probe(video) or {}
                dur = float(info.get("duration") or 0.0)
                w = int(info.get("width") or 0)
                h = int(info.get("height") or 0)
            ok = grab_frame(video, max(0.0, dur * 0.25), png)
            return (bool(ok), w, h)

        def done(res):
            ok, w, h = res
            if not ok or not Path(png).is_file():
                if req == self._frame_request:
                    self.style_tab.set_frame(None)
                return
            self._frame_cache[video] = (png, w, h)
            if req == self._frame_request:
                self.style_tab.set_frame(QPixmap(png), w, h)

        def failed(_tb, exc):
            if req == self._frame_request:
                self.style_tab.set_frame(None)

        start_thread(work, done, failed)

    # ================================================================== drag & drop on the window
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = local_paths_from_mime(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)
        else:
            event.ignore()

    # ================================================================== start / validation
    def _entries_in_order(self) -> list[QueueEntry]:
        out = []
        for i in range(self.queue.topLevelItemCount()):
            e = self._entry_for(self.queue.topLevelItem(i))
            if e is not None:
                out.append(e)
        return out

    def start_job(self) -> None:
        if self._runner is not None or self._starting:
            return
        cfg = self.gather_config()
        self.save_settings()
        entries = self._entries_in_order()
        todo = [e for e in entries if e.status != logic.STATUS_DONE]
        if entries and not todo:
            ans = QMessageBox.question(
                self, "Everything is done",
                "All videos in the list are already finished. Process them again with the "
                "current settings?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
            todo = entries
        videos = [e.path for e in todo]

        issues = logic.validate_job(cfg, videos)
        if self.output_tab.uses_custom_folder() and not cfg.output.output_dir.strip():
            issues.insert(0, logic.Issue("error", "You chose “This folder:” under Save to, but no "
                                                  "folder is set. Click Browse to choose one.",
                                         "no_folder"))
        errors = [i for i in issues if i.level == "error"]
        warnings = [i for i in issues if i.level != "error"]
        if errors:
            if any(i.key == "no_videos" for i in errors):
                self.tabs.setCurrentIndex(0)
            QMessageBox.warning(self, "Almost ready",
                                "Please fix this first:\n\n" + "\n\n".join(f"• {i.message}" for i in errors))
            return
        if warnings:
            box = QMessageBox(QMessageBox.Icon.Information, "Before you start",
                              "\n\n".join(f"• {i.message}" for i in warnings), parent=self)
            go = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Go back", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(go)
            box.exec()
            if box.clickedButton() is not go:
                return

        if cfg.translation.backend == "ollama" and cfg.translation.target_languages:
            self._check_ollama_then_launch(cfg, videos)
        else:
            self._launch(cfg, videos)

    def _check_ollama_then_launch(self, cfg: JobConfig, videos: list[str]) -> None:
        url = cfg.translation.base_url.strip() or self.models_tab.ollama_url()
        self._starting = True
        self.start_btn.setEnabled(False)
        self.stage_label.setText("Checking that Ollama is running…")

        def work():
            from ..translate.ollama import is_running
            return bool(is_running(url))

        def proceed(running):
            self._starting = False
            self.start_btn.setEnabled(True)
            self.stage_label.setText("Ready.")
            if not running:
                box = QMessageBox(QMessageBox.Icon.Warning, "Ollama is not running",
                                  f"Lisan can't reach Ollama at {url}.\n\nOpen the Ollama app (or "
                                  "install it free from ollama.com) and try again. If you start "
                                  "anyway, transcription works but translation will fail.",
                                  parent=self)
                go = box.addButton("Start anyway", QMessageBox.ButtonRole.AcceptRole)
                cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                box.setDefaultButton(cancel)
                box.exec()
                if box.clickedButton() is not go:
                    return
            self._launch(cfg, videos)

        start_thread(work, proceed, lambda _tb, _e: proceed(False))

    def _launch(self, cfg: JobConfig, videos: list[str]) -> None:
        from .runner import JobRunner

        for p in videos:
            e = self._entries.get(p)
            if e is not None:
                e.info = {}
                self._set_status(e, logic.STATUS_WAITING)
        self._run_paths = list(videos)
        self._cur = {}
        self._fatal_shown = False
        runner = JobRunner(videos, cfg)
        q = Qt.ConnectionType.QueuedConnection
        runner.video_started.connect(self._on_video_started, q)
        runner.video_event.connect(self._on_video_event, q)
        runner.video_finished.connect(self._on_video_finished, q)
        runner.review_requested.connect(self._on_review_requested, q)
        runner.queue_finished.connect(self._on_queue_finished, q)
        self._runner = runner
        self._set_running(True)
        n = len(videos)
        self.log(f"Starting {n} video{'s' if n != 1 else ''}…", "info")
        runner.start()

    def _set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if running:
            self.progress.setValue(0)
            self.stage_label.setText("Starting…")
        else:
            self.setWindowTitle(WINDOW_TITLE)
        self._update_queue_buttons()

    def cancel_job(self) -> None:
        if self._runner is None:
            return
        self._runner.cancel()
        self.cancel_btn.setEnabled(False)
        self.stage_label.setText("Cancelling…")
        self.log("Cancelling…", "warning")

    # ================================================================== runner slots (GUI thread)
    @Slot(int, str)
    def _on_video_started(self, index: int, path: str) -> None:
        self._cur = {"index": index, "path": path, "phase": "transcribe", "stage": "Starting",
                     "sidx": 0, "stot": 1, "frac": 0.0}
        e = self._entries.get(path)
        if e is not None:
            self._set_status(e, logic.STATUS_RUNNING, "Starting…")
        self.log(f"▶ {Path(path).name}", "info")
        self._refresh_progress()

    @Slot(int, str, object)
    def _on_video_event(self, index: int, kind: str, payload) -> None:
        p = payload or {}
        if kind == "log":
            self.log(str(p.get("message", "")), str(p.get("level", "info")))
            return
        if not self._cur or self._cur.get("index") != index:
            return
        if kind == "phase":
            ph = p.get("phase", "")
            if ph == "review":
                e = self._entries.get(self._cur.get("path", ""))
                if e is not None:
                    self._set_status(e, logic.STATUS_REVIEW)
                self.stage_label.setText("Waiting for you to review the transcript…")
                return
            self._cur.update(phase=ph, stage="", sidx=0, stot=1, frac=0.0)
        elif kind == "stage":
            self._cur.update(stage=str(p.get("name", "")), sidx=int(p.get("index", 0) or 0),
                             stot=int(p.get("total", 1) or 1), frac=0.0, phase=p.get("phase", self._cur["phase"]))
        elif kind == "progress":
            self._cur["frac"] = float(p.get("fraction", 0.0) or 0.0)
            self._cur["phase"] = p.get("phase", self._cur["phase"])
        e = self._entries.get(self._cur.get("path", ""))
        if e is not None and e.status == logic.STATUS_RUNNING and self._cur.get("stage"):
            e.item.setText(COL_STATUS, logic.running_status(self._cur["stage"], self._cur["frac"]))
        self._refresh_progress()

    def _refresh_progress(self) -> None:
        if not self._cur or self._runner is None:
            return
        total = max(1, self._runner.total())
        idx = int(self._cur.get("index", 0))
        vf = logic.video_fraction(self._cur.get("phase", "transcribe"), int(self._cur.get("sidx", 0)),
                                  int(self._cur.get("stot", 1)), float(self._cur.get("frac", 0.0)))
        overall = logic.overall_fraction(idx, total, vf)
        self.progress.setValue(int(overall * 1000))
        self.stage_label.setText(logic.stage_label(idx, total, self._cur.get("stage", ""),
                                                   int(self._cur.get("sidx", 0)),
                                                   int(self._cur.get("stot", 1)),
                                                   float(self._cur.get("frac", 0.0))))
        self.setWindowTitle(f"{int(overall * 100)}% - {WINDOW_TITLE}")

    @Slot(int, object)
    def _on_video_finished(self, index: int, info) -> None:
        info = dict(info or {})
        path = info.get("video", "")
        e = self._entries.get(path)
        st = info.get("status", logic.STATUS_FAILED)
        name = Path(path).name
        if e is not None:
            e.info = info
            e.output_dir = info.get("output_dir", "") or e.output_dir
            self._set_status(e, st)
        for w in info.get("warnings", []) or []:
            self.log(f"{name}: {w}", "warning")
        if st == logic.STATUS_DONE:
            n = len(info.get("files", []) or [])
            self.log(f"Finished {name}: {n} file{'s' if n != 1 else ''} created.", "success")
        elif st == logic.STATUS_CANCELLED:
            self.log(f"Cancelled {name}.", "warning")
        else:
            self.log(f"Failed {name}: {info.get('error', '')}", "error")
            if info.get("details"):
                self.log(info["details"], "debug")
            if info.get("is_oom"):
                self._show_oom(name, info.get("details", "") or info.get("error", ""))
            elif info.get("translation_fatal") and not self._fatal_shown:
                self._fatal_shown = True   # once per job: every later video would say the same
                self._show_translation_problem(name, info.get("error", ""), info.get("details", ""))
        self._update_queue_buttons()

    def _show_translation_problem(self, name: str, error: str, details: str) -> None:
        box = QMessageBox(QMessageBox.Icon.Warning, "Translation could not run",
                          "Lisan could not translate the subtitles:\n\n" + (error or "unknown error"),
                          parent=self)
        box.setInformativeText(
            f"Video: {name}\nCheck the translation engine on the Models tab: is Ollama running "
            "and is the model installed? Are the API key, address and model name right? "
            "The transcript is saved, so running the video again skips speech recognition.")
        if details:
            box.setDetailedText(details)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _show_oom(self, name: str, details: str) -> None:
        box = QMessageBox(QMessageBox.Icon.Warning, "Out of GPU memory", OOM_MESSAGE, parent=self)
        box.setInformativeText(f"Video: {name}\nThe other videos in the queue continue.")
        if details:
            box.setDetailedText(details)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    @Slot(int, object)
    def _on_review_requested(self, index: int, transcript) -> None:
        runner = self._runner
        if runner is None:
            return
        path = self._cur.get("path", "")
        try:
            from .dialogs.review_dialog import TranscriptReviewDialog
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()
            QApplication.alert(self)
            self._notify("Transcript ready for review", Path(path).name)
            dlg = TranscriptReviewDialog(transcript, path, self)
            if dlg.exec():   # 1 = Accepted (Continue), 0 = Rejected (Cancel job)
                edited = dlg.edited_transcript()
                n = sum(1 for s in edited.sentences if getattr(s, "edited", False))
                self.log(f"Transcript reviewed ({n} sentence{'s' if n != 1 else ''} edited).", "info")
                runner.submit_review(edited)
                e = self._entries.get(path)
                if e is not None:
                    self._set_status(e, logic.STATUS_RUNNING, "Continuing…")
            else:
                runner.submit_review(None)
                self.cancel_job()
        except Exception as exc:  # noqa: BLE001
            self.log(f"Could not show the review window: {exc}. Continuing without changes.", "error")
            runner.submit_review(transcript)

    @Slot(object)
    def _on_queue_finished(self, results) -> None:
        runner = self._runner
        self._runner = None
        if runner is not None:
            runner.wait(5000)
            # keep a reference until the next job so the QThread is never destroyed while
            # Qt is still delivering its last queued signals
            self._finished_runner = runner
        results = list(results or [])
        self._set_running(False)
        self._cur = {}
        done = sum(1 for r in results if r.get("status") == logic.STATUS_DONE)
        failed = sum(1 for r in results if r.get("status") == logic.STATUS_FAILED)
        cancelled = any(r.get("status") == logic.STATUS_CANCELLED for r in results)
        self.progress.setValue(1000 if not cancelled else self.progress.value())
        msg = f"Finished: {done} done" + (f", {failed} failed" if failed else "") + (" (cancelled)" if cancelled else "")
        self.stage_label.setText(msg + ".")
        self.log(msg, "success" if not failed and not cancelled else "warning")
        if self._closing or not results:
            return
        if not cancelled:
            self._notify("Lisan finished" if not failed else "Lisan finished with problems",
                         f"{done} video{'s' if done != 1 else ''} done"
                         + (f", {failed} failed" if failed else "") + ".")
            QApplication.alert(self)
        from .dialogs.summary_dialog import SummaryDialog
        dlg = SummaryDialog(results, self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.open()

    # ================================================================== notifications
    def _notify(self, title: str, message: str) -> None:
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            if self._tray is None:
                self._tray = QSystemTrayIcon(app_icon(), self)
                self._tray.setToolTip(APP_NAME)
                self._tray.activated.connect(self._on_tray_activated)
            self._tray.show()
            if QSystemTrayIcon.supportsMessages():
                self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 8000)
        except Exception:
            pass

    def _on_tray_activated(self, _reason) -> None:
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    # ================================================================== tools & help
    def show_doctor(self) -> None:
        from .dialogs.doctor_dialog import DoctorDialog
        dlg = DoctorDialog(self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.open()

    def show_burn_dialog(self) -> None:
        from .dialogs.burn_dialog import BurnDialog
        if self._burn_dialog is not None:
            try:
                if self._burn_dialog.isVisible():
                    self._burn_dialog.raise_()
                    self._burn_dialog.activateWindow()
                    return
            except RuntimeError:
                self._burn_dialog = None
        sel = self._selected_entries()
        video = sel[0].path if sel and logic.is_video(sel[0].path) else ""
        dlg = BurnDialog(self.gather_config(), self.state, video, self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.destroyed.connect(lambda *_: setattr(self, "_burn_dialog", None))
        self._burn_dialog = dlg
        dlg.show()

    def _guide_path(self) -> Optional[Path]:
        for rel in ("docs/USER_GUIDE.md", "docs/QUICKSTART.md", "docs/quickstart.md",
                    "docs/user_guide.md", "README.md"):
            p = REPO_ROOT / rel
            if p.is_file():
                return p
        return None

    def show_quick_start(self) -> None:
        text = (
            "<h3>Quick start</h3>"
            "<ol>"
            "<li><b>Add videos</b>: drag them onto the window or click the drop area.</li>"
            "<li><b>Languages & Output</b>: tick the languages to translate to (or none) and "
            "choose what you want: subtitle files, a burned-in video, or a video with selectable "
            "tracks.</li>"
            "<li><b>Models</b>: the defaults work well. For translation, install the free "
            "<a href='https://ollama.com'>Ollama</a> app, or use a Cloud API key.</li>"
            "<li><b>Subtitle Style</b>: pick a look for burned-in subtitles; select a video in the "
            "list to preview it on a real frame.</li>"
            "<li>Click <b>▶ Start</b>. Results go to a “&lt;name&gt; - subtitles” folder next to "
            "each video.</li>"
            "</ol>"
            "<p>Problems? Use <b>Check system</b> at the bottom right.</p>")
        box = QMessageBox(self)
        box.setWindowTitle("Quick start guide")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(text)
        box.setIconPixmap(app_icon().pixmap(64, 64))
        guide = self._guide_path()
        full = box.addButton("Open full guide", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is full:
            if guide is not None:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
            else:
                QDesktopServices.openUrl(QUrl(README_URL))

    def show_about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>AI subtitles and translation for content creators.</p>"
            "<p>Transcribes with Whisper, translates with local or cloud AI models, and writes "
            "subtitle files, burned-in videos and videos with selectable tracks. Everything can "
            "run on your own computer.</p>"
            f"<p>Open source. <a href='{ISSUES_URL}'>Report a problem</a></p>"
            "<p style='color:gray'>Lisan (لسان) means “tongue” or “language” in Arabic.</p>")

    # ================================================================== closing
    def closeEvent(self, event) -> None:
        if self._runner is not None:
            ans = QMessageBox.question(
                self, "A job is running",
                "Lisan is still working. Stop the job and quit? Finished videos keep their "
                "results, and an interrupted video resumes where it stopped next time.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._closing = True
            runner = self._runner
            runner.cancel()
            runner.wait(15000)
        self._closing = True
        self.save_settings()
        wait_all(2000)
        if self._tray is not None:
            self._tray.hide()
        if self._tmpdir:
            shutil.rmtree(self._tmpdir, ignore_errors=True)
        super().closeEvent(event)
