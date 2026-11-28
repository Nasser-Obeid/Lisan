"""Tab 1: "Languages & Output" - what the user wants and where it goes."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QFileDialog,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QRadioButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ... import languages
from ...config import JobConfig
from ..logic import language_label, sorted_languages
from ..widgets.combos import combo_data, fill_combo, set_combo_data
from ..widgets.language_picker import LanguagePicker
from .common import hint, scrollable

CODE_ROLE = Qt.ItemDataRole.UserRole


class OutputTab(QWidget):
    changed = Signal()
    targets_changed = Signal(list)
    spoken_changed = Signal(str)
    burn_changed = Signal()

    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._applying = False

        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        # ---------------------------------------------------------------- languages
        lang_box = QGroupBox("Languages")
        lv = QVBoxLayout(lang_box)
        lv.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(QLabel("Spoken language"))
        self.spoken = QComboBox()
        self.spoken.setToolTip("The language people speak in the video. “Auto-detect” works well; "
                               "pick the language yourself if the video starts with music or "
                               "silence, or mixes languages.")
        fill_combo(self.spoken, [("Auto-detect", "auto")] +
                   [(language_label(l.code), l.code) for l in sorted_languages()
                    if l.code in languages.WHISPER_SOURCE_CODES])
        self.spoken.setMaxVisibleItems(20)
        self.spoken.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(self.spoken, 1)
        lv.addLayout(row)

        lv.addWidget(QLabel("Translate to"))
        self.picker = LanguagePicker()
        lv.addWidget(self.picker)
        lv.addWidget(hint("Leave empty to create subtitles in the spoken language only."))
        root.addWidget(lang_box)

        # ---------------------------------------------------------------- outputs
        out_box = QGroupBox("What do you want to get?")
        ov = QVBoxLayout(out_box)
        ov.setSpacing(7)
        self.cb_srt = QCheckBox("Subtitle files (.srt)")
        self.cb_srt.setToolTip("Standard subtitle files that YouTube, Premiere, DaVinci Resolve, "
                               "CapCut and almost every player can use. One file per language.")
        ov.addWidget(self.cb_srt)
        extra = QHBoxLayout()
        extra.setContentsMargins(26, 0, 0, 0)
        self.cb_vtt = QCheckBox("Also .vtt")
        self.cb_vtt.setObjectName("small")
        self.cb_vtt.setToolTip("WebVTT files, used by web players and some platforms.")
        self.cb_ass = QCheckBox("Also .ass")
        self.cb_ass.setObjectName("small")
        self.cb_ass.setToolTip("Styled subtitles (your font, colours and position from the "
                               "Subtitle Style tab). Players like VLC and mpv show the style.")
        extra.addWidget(self.cb_vtt)
        extra.addWidget(self.cb_ass)
        extra.addStretch(1)
        ov.addLayout(extra)

        self.cb_burn = QCheckBox("Burn subtitles into the video (hard subtitles)")
        self.cb_burn.setToolTip("Makes a new copy of the video with the subtitles drawn into the "
                                "picture, using your Subtitle Style. They can't be turned off. "
                                "Best for Instagram, TikTok and Shorts. This re-encodes the video "
                                "and takes a while.")
        ov.addWidget(self.cb_burn)
        self.burn_panel = QWidget()
        bp = QVBoxLayout(self.burn_panel)
        bp.setContentsMargins(26, 0, 0, 4)
        bp.setSpacing(4)
        bp.addWidget(QLabel("Burn language"))
        self.burn_list = QListWidget()
        self.burn_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.burn_list.setMaximumHeight(110)
        self.burn_list.setToolTip("Which subtitles to burn in. One video is made per language.")
        bp.addWidget(self.burn_list)
        bp.addWidget(hint("One video is made per ticked language."))
        ov.addWidget(self.burn_panel)

        emb = QHBoxLayout()
        self.cb_embed = QCheckBox("Video with selectable subtitle tracks")
        self.cb_embed.setToolTip("Makes a copy of the video with every language inside it as a "
                                 "track viewers can switch on and off (like a DVD). Fast: the "
                                 "video is not re-encoded.")
        self.container = QComboBox()
        fill_combo(self.container, [("MKV (best)", "mkv"), ("MP4", "mp4")])
        self.container.setToolTip("MKV supports every subtitle feature and plays in VLC/mpv. MP4 "
                                  "works in more places (phones, QuickTime) but drops styling.")
        emb.addWidget(self.cb_embed)
        emb.addWidget(self.container)
        emb.addStretch(1)
        ov.addLayout(emb)

        self.cb_source = QCheckBox("Include subtitles in the original language")
        self.cb_source.setToolTip("Also create subtitles in the spoken language (for example, "
                                  "English subtitles for an English video), not only translations.")
        ov.addWidget(self.cb_source)
        root.addWidget(out_box)

        # ---------------------------------------------------------------- save to
        save_box = QGroupBox("Save to")
        sv = QVBoxLayout(save_box)
        self.rb_next = QRadioButton("Next to each video (in a '<name> - subtitles' folder)")
        self.rb_next.setToolTip("For “My Video.mp4”, files go to a folder called "
                                "“My Video - subtitles” next to the video.")
        self.rb_folder = QRadioButton("This folder:")
        self.rb_folder.setToolTip("Put everything in one folder you choose. Each video still gets "
                                  "its own subfolder so files never mix.")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_next)
        grp.addButton(self.rb_folder)
        sv.addWidget(self.rb_next)
        frow = QHBoxLayout()
        frow.addWidget(self.rb_folder)
        self.out_path = QLineEdit()
        self.out_path.setPlaceholderText("Choose a folder…")
        self.out_path.setToolTip("The folder where subtitles and videos are saved.")
        self.browse = QPushButton("Browse…")
        self.browse.setToolTip("Choose the output folder.")
        frow.addWidget(self.out_path, 1)
        frow.addWidget(self.browse)
        sv.addLayout(frow)
        root.addWidget(save_box)
        root.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(inner))

        # ---------------------------------------------------------------- signals
        self.spoken.currentIndexChanged.connect(self._on_spoken)
        self.picker.changed.connect(self._on_targets)
        for cb in (self.cb_srt, self.cb_vtt, self.cb_ass, self.cb_embed, self.cb_source):
            cb.toggled.connect(self._emit_changed)
        self.cb_burn.toggled.connect(self._on_burn_toggled)
        self.cb_embed.toggled.connect(self._sync_enabled)
        self.container.currentIndexChanged.connect(self._emit_changed)
        self.burn_list.itemChanged.connect(self._on_burn_item)
        self.rb_next.toggled.connect(self._sync_enabled)
        self.rb_folder.toggled.connect(self._emit_changed)
        self.out_path.textChanged.connect(self._emit_changed)
        self.browse.clicked.connect(self._browse)

        self.apply(JobConfig())

    # ------------------------------------------------------------------ helpers
    def _emit_changed(self, *_a) -> None:
        if not self._applying:
            self.changed.emit()

    def _sync_enabled(self, *_a) -> None:
        self.burn_panel.setVisible(self.cb_burn.isChecked())
        self.container.setEnabled(self.cb_embed.isChecked())
        custom = self.rb_folder.isChecked()
        self.out_path.setEnabled(custom)
        self.browse.setEnabled(custom)
        self._emit_changed()

    def _on_spoken(self, *_a) -> None:
        if not self._applying:
            self.spoken_changed.emit(self.spoken_code())
            self.changed.emit()

    def _on_targets(self, codes: list) -> None:
        self._rebuild_burn_list(self.burn_codes())
        if not self._applying:
            self.targets_changed.emit(list(codes))
            self.changed.emit()

    def _on_burn_toggled(self, on: bool) -> None:
        if on and not self.burn_codes() and not self._applying:
            # sensible default: the first translation, else the original language
            want = self.picker.selected()[:1] or ["src"]
            self._rebuild_burn_list(want)
        self._sync_enabled()
        if not self._applying:
            self.burn_changed.emit()

    def _on_burn_item(self, _item: QListWidgetItem) -> None:
        if not self._applying:
            self.burn_changed.emit()
            self.changed.emit()

    def _rebuild_burn_list(self, checked: list[str]) -> None:
        targets = self.picker.selected()
        codes = ["src"] + [c for c in targets if c != "src"]
        stale = [c for c in checked if c not in codes]
        self.burn_list.blockSignals(True)
        self.burn_list.clear()
        for code in codes + stale:
            text = language_label(code) if code != "src" else "Original language"
            if code in stale:
                text += "  (not in Translate to)"
            it = QListWidgetItem(text)
            it.setData(CODE_ROLE, code)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if code in checked else Qt.CheckState.Unchecked)
            self.burn_list.addItem(it)
        self.burn_list.blockSignals(False)

    def _browse(self) -> None:
        start = self.out_path.text().strip() or self.state.get("last_folder", "") or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Choose where to save the results", start)
        if d:
            self.out_path.setText(d)
            self.rb_folder.setChecked(True)
            self.state["custom_output_dir"] = d

    # ------------------------------------------------------------------ queries
    def spoken_code(self) -> str:
        return str(combo_data(self.spoken, "auto"))

    def targets(self) -> list[str]:
        return self.picker.selected()

    def burn_codes(self) -> list[str]:
        out = []
        for i in range(self.burn_list.count()):
            it = self.burn_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(str(it.data(CODE_ROLE)))
        return out

    def uses_custom_folder(self) -> bool:
        return self.rb_folder.isChecked()

    # ------------------------------------------------------------------ config
    def apply(self, cfg: JobConfig) -> None:
        self._applying = True
        try:
            set_combo_data(self.spoken, cfg.transcription.language or "auto",
                           language_label(cfg.transcription.language))
            self.picker.set_selected(list(cfg.translation.target_languages))
            o = cfg.output
            self.cb_srt.setChecked(o.write_srt)
            self.cb_vtt.setChecked(o.write_vtt)
            self.cb_ass.setChecked(o.write_ass)
            self.cb_burn.setChecked(o.burn)
            self._rebuild_burn_list(list(o.burn_languages))
            self.cb_embed.setChecked(o.embed)
            set_combo_data(self.container, o.embed_container or "mkv")
            self.cb_source.setChecked(o.include_source)
            if o.output_dir.strip():
                self.rb_folder.setChecked(True)
                self.rb_next.setChecked(False)
                self.out_path.setText(o.output_dir)
            else:
                self.rb_next.setChecked(True)
                self.rb_folder.setChecked(False)
                self.out_path.setText(self.state.get("custom_output_dir", ""))
            self._sync_enabled()
        finally:
            self._applying = False

    def gather(self, cfg: JobConfig) -> None:
        cfg.transcription.language = self.spoken_code()
        cfg.translation.target_languages = self.targets()
        o = cfg.output
        o.write_srt = self.cb_srt.isChecked()
        o.write_vtt = self.cb_vtt.isChecked()
        o.write_ass = self.cb_ass.isChecked()
        o.burn = self.cb_burn.isChecked()
        o.burn_languages = self.burn_codes()
        o.embed = self.cb_embed.isChecked()
        o.embed_container = str(combo_data(self.container, "mkv"))
        o.include_source = self.cb_source.isChecked()
        if self.rb_folder.isChecked():
            o.output_dir = self.out_path.text().strip()
            if o.output_dir:
                self.state["custom_output_dir"] = o.output_dir
        else:
            o.output_dir = ""
