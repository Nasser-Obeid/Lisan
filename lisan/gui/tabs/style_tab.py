"""Tab 3: "Subtitle Style" - font, colours, position, with a live preview."""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QFontDatabase, QPixmap
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QFileDialog, QFontComboBox,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from ... import languages
from ...config import JobConfig, StyleConfig
from ..logic import language_label, sample_text
from ..widgets.color_button import ColorButton
from ..widgets.combos import combo_data, fill_combo, set_combo_data
from ..widgets.style_preview import StylePreview
from .common import dspin, form, hint, label, scrollable

NARROW_WIDTH = 820


def _presets() -> dict:
    try:
        from ...core.style import PRESETS
        if isinstance(PRESETS, dict) and PRESETS:
            return PRESETS
    except Exception:
        pass
    return {"Classic": {}}


def _apply_preset(style: StyleConfig, name: str) -> StyleConfig:
    try:
        from ...core.style import apply_preset
        res = apply_preset(style, name)
        if isinstance(res, StyleConfig):
            res.preset = name
            return res
    except Exception:
        pass
    overrides = _presets().get(name, {}) or {}
    names = {f.name for f in dataclasses.fields(StyleConfig)}
    res = dataclasses.replace(style, **{k: v for k, v in overrides.items() if k in names})
    res.preset = name
    return res


class _PercentSlider(QWidget):
    """Slider 0..100 % with a value label; value() returns 0..1."""

    value_changed = Signal(float)

    def __init__(self, tip: str = "") -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setToolTip(tip)
        self.lab = QLabel("0%")
        self.lab.setMinimumWidth(38)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.lab)
        self.slider.valueChanged.connect(self._changed)

    def _changed(self, v: int) -> None:
        self.lab.setText(f"{v}%")
        self.value_changed.emit(v / 100.0)

    def value(self) -> float:
        return self.slider.value() / 100.0

    def set_value(self, f: float) -> None:
        self.slider.setValue(int(round(max(0.0, min(1.0, float(f))) * 100)))
        self.lab.setText(f"{self.slider.value()}%")


class StyleTab(QWidget):
    changed = Signal()

    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._applying = False
        self._font_family = "Arial"
        self._font_file = ""
        self._font_file_family = ""
        self._preset = "Classic"
        self._targets: list[str] = []
        self._spoken = "auto"

        controls = QWidget()
        cv = QVBoxLayout(controls)
        cv.setContentsMargins(14, 14, 8, 14)
        cv.setSpacing(12)

        # ---------------------------------------------------------------- text
        tbox = QGroupBox("Text")
        f = form()
        prow = QHBoxLayout()
        self.preset = QComboBox()
        for name in _presets():
            self.preset.addItem(str(name), str(name))
        self.preset.setToolTip("Ready-made looks. Pick one, then adjust anything you like.")
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setToolTip("Undo your changes and go back to the selected preset.")
        prow.addWidget(self.preset, 1)
        prow.addWidget(self.reset_btn)
        f.addRow(label("Preset"), prow)

        frow = QHBoxLayout()
        self.font_combo = QFontComboBox()
        self.font_combo.setToolTip("The font for burned-in and .ass subtitles. Pick one that "
                                   "supports your languages (e.g. Noto Sans Arabic for Arabic).")
        self.font_file_btn = QPushButton("Use font file…")
        self.font_file_btn.setToolTip("Use a .ttf or .otf font file that isn't installed on this computer.")
        frow.addWidget(self.font_combo, 1)
        frow.addWidget(self.font_file_btn)
        f.addRow(label("Font"), frow)
        ffrow = QHBoxLayout()
        self.font_file_label = hint("", wrap=False)
        self.font_file_clear = QToolButton()
        self.font_file_clear.setText("×")
        self.font_file_clear.setToolTip("Stop using the font file.")
        ffrow.addWidget(self.font_file_label, 1)
        ffrow.addWidget(self.font_file_clear)
        self.font_file_row = QWidget()
        self.font_file_row.setLayout(ffrow)
        ffrow.setContentsMargins(0, 0, 0, 0)
        f.addRow("", self.font_file_row)

        srow = QHBoxLayout()
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(20, 150)
        self.size_spin = dspin(2.0, 15.0, 0.1, 1, " %")
        tip = "Text height as a percentage of the video height, so it looks the same at any resolution."
        self.size_slider.setToolTip(tip)
        self.size_spin.setToolTip(tip)
        srow.addWidget(self.size_slider, 1)
        srow.addWidget(self.size_spin)
        f.addRow(label("Size"), srow)

        brow = QHBoxLayout()
        self.bold = QCheckBox("Bold")
        self.italic = QCheckBox("Italic")
        brow.addWidget(self.bold)
        brow.addWidget(self.italic)
        brow.addStretch(1)
        f.addRow("", brow)
        tbox.setLayout(f)
        cv.addWidget(tbox)

        # ---------------------------------------------------------------- colours & effects
        cbox = QGroupBox("Colours & effects")
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        self.c_text = ColorButton("#FFFFFF", "Text colour")
        self.c_outline = ColorButton("#000000", "Outline colour")
        self.c_box = ColorButton("#000000", "Box colour")
        self.c_shadow = ColorButton("#000000", "Shadow colour")
        for i, (lab_, btn, tip_) in enumerate((
                ("Text colour", self.c_text, "Colour of the letters."),
                ("Outline colour", self.c_outline, "Colour of the thin border around each letter."),
                ("Box colour", self.c_box, "Colour of the background box (when Background is Box)."),
                ("Shadow colour", self.c_shadow, "Colour of the drop shadow."))):
            btn.setToolTip(tip_)
            g.addWidget(QLabel(lab_), i // 2, (i % 2) * 2)
            g.addWidget(btn, i // 2, (i % 2) * 2 + 1)
        cform = form()
        self.outline = dspin(0.0, 10.0, 0.5, 1, " px",
                             "Thickness of the border around the letters (at 1080p). A border keeps "
                             "text readable on bright scenes.")
        cform.addRow(label("Outline width"), self.outline)
        self.shadow = dspin(0.0, 10.0, 0.5, 1, " px", "How far the shadow falls (at 1080p). 0 = no shadow.")
        cform.addRow(label("Shadow"), self.shadow)
        self.shadow_opacity = _PercentSlider("How strong the shadow is.")
        cform.addRow(label("Shadow opacity"), self.shadow_opacity)
        self.background = QComboBox()
        fill_combo(self.background, [("None", "none"), ("Box", "box")])
        self.background.setToolTip("“Box” puts a coloured rectangle behind the text, like YouTube "
                                   "captions. Very readable on busy videos.")
        cform.addRow(label("Background"), self.background)
        self.box_opacity = _PercentSlider("How see-through the box is. 100% = solid.")
        cform.addRow(label("Box opacity"), self.box_opacity)
        self.box_padding = dspin(0.0, 40.0, 1.0, 1, " px", "Space between the text and the edge of the box (at 1080p).")
        cform.addRow(label("Box padding"), self.box_padding)
        cvl = QVBoxLayout()
        cvl.addLayout(g)
        cvl.addLayout(cform)
        cbox.setLayout(cvl)
        cv.addWidget(cbox)

        # ---------------------------------------------------------------- position
        pbox = QGroupBox("Position")
        pf = form()
        self.position = QComboBox()
        fill_combo(self.position, [("Bottom", "bottom"), ("Middle", "middle"), ("Top", "top")])
        self.position.setToolTip("Where the subtitles sit on screen. Use Middle or Top for vertical "
                                 "videos where the app's buttons cover the bottom.")
        pf.addRow(label("Position"), self.position)
        self.margin_v = dspin(0.0, 45.0, 0.5, 1, " %", "Distance from the bottom (or top) edge, "
                                                        "as a percentage of the video height.")
        pf.addRow(label("Vertical margin"), self.margin_v)
        self.margin_h = dspin(0.0, 40.0, 0.5, 1, " %", "Space kept free at the left and right "
                                                        "edges, as a percentage of the video width.")
        pf.addRow(label("Side margin"), self.margin_h)
        self.bilingual = QCheckBox("Bilingual (show original language small above the translation)")
        self.bilingual.setToolTip("Burned videos show two lines: the original words in small text "
                                  "and the translation below. Great for language learners.")
        pf.addRow("", self.bilingual)
        self.sec_size = dspin(1.0, 12.0, 0.1, 1, " %", "Size of the small original-language line.")
        pf.addRow(label("Secondary size"), self.sec_size)
        self.sec_color = ColorButton("#FFE680", "Secondary colour")
        self.sec_color.setToolTip("Colour of the small original-language line.")
        pf.addRow(label("Secondary colour"), self.sec_color)
        pbox.setLayout(pf)
        cv.addWidget(pbox)
        cv.addStretch(1)
        self._pos_form = pf
        self._col_form = cform

        # ---------------------------------------------------------------- preview
        pv = QWidget()
        pvl = QVBoxLayout(pv)
        pvl.setContentsMargins(8, 14, 14, 14)
        prow2 = QHBoxLayout()
        prow2.addWidget(QLabel("Preview language"))
        self.preview_lang = QComboBox()
        self.preview_lang.setToolTip("Which language to show in the preview.")
        prow2.addWidget(self.preview_lang, 1)
        pvl.addLayout(prow2)
        self.preview = StylePreview()
        pvl.addWidget(self.preview, 1)
        pvl.addWidget(hint("This is a close preview. The burned video uses exactly these settings."))

        self._split = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._split.setContentsMargins(0, 0, 0, 0)
        self._split.setSpacing(0)
        self._controls_scroll = scrollable(controls)
        self._controls_scroll.setMinimumWidth(340)
        self._split.addWidget(self._controls_scroll, 5)
        self._split.addWidget(pv, 6)
        self._narrow = False

        # ---------------------------------------------------------------- signals
        self.preset.currentIndexChanged.connect(self._on_preset)
        self.reset_btn.clicked.connect(self._reset)
        self.font_combo.currentFontChanged.connect(self._on_font)
        self.font_file_btn.clicked.connect(self._pick_font_file)
        self.font_file_clear.clicked.connect(self._clear_font_file)
        self.size_slider.valueChanged.connect(self._on_size_slider)
        self.size_spin.valueChanged.connect(self._on_size_spin)
        for w in (self.bold, self.italic, self.bilingual):
            w.toggled.connect(self._changed)
        for b in (self.c_text, self.c_outline, self.c_box, self.c_shadow, self.sec_color):
            b.color_changed.connect(self._changed)
        for s in (self.outline, self.shadow, self.box_padding, self.margin_v, self.margin_h, self.sec_size):
            s.valueChanged.connect(self._changed)
        for sl in (self.shadow_opacity, self.box_opacity):
            sl.value_changed.connect(self._changed)
        for c in (self.background, self.position):
            c.currentIndexChanged.connect(self._changed)
        self.preview_lang.currentIndexChanged.connect(self._on_preview_lang)

        self.apply(JobConfig())
        self.set_languages([], "auto")

    # ------------------------------------------------------------------ layout
    def resizeEvent(self, event) -> None:
        narrow = self.width() < NARROW_WIDTH
        if narrow != self._narrow:
            self._narrow = narrow
            self._split.setDirection(QBoxLayout.Direction.TopToBottom if narrow
                                     else QBoxLayout.Direction.LeftToRight)
            self._controls_scroll.setMinimumWidth(0 if narrow else 340)
        super().resizeEvent(event)

    # ------------------------------------------------------------------ events
    def _changed(self, *_a) -> None:
        self._sync_enabled()
        self._update_preview()
        if not self._applying:
            self.changed.emit()

    def _sync_enabled(self) -> None:
        boxed = combo_data(self.background, "none") == "box"
        self._col_form.setRowVisible(self.box_opacity, boxed)
        self._col_form.setRowVisible(self.box_padding, boxed)
        self.c_box.setEnabled(boxed)
        bi = self.bilingual.isChecked()
        self.sec_size.setEnabled(bi)
        self.sec_color.setEnabled(bi)
        self.margin_v.setEnabled(combo_data(self.position, "bottom") != "middle")
        self.font_file_row.setVisible(bool(self._font_file))

    def _on_size_slider(self, v: int) -> None:
        self.size_spin.blockSignals(True)
        self.size_spin.setValue(v / 10.0)
        self.size_spin.blockSignals(False)
        self._changed()

    def _on_size_spin(self, v: float) -> None:
        self.size_slider.blockSignals(True)
        self.size_slider.setValue(int(round(v * 10)))
        self.size_slider.blockSignals(False)
        self._changed()

    def _on_font(self, font: QFont) -> None:
        if self._applying:
            return
        self._font_family = font.family()
        self._changed()

    def _on_preset(self, *_a) -> None:
        if self._applying:
            return
        name = str(combo_data(self.preset, "Classic"))
        style = _apply_preset(self.current_style(), name)
        self._apply_style(style)
        self.changed.emit()

    def _reset(self) -> None:
        name = str(combo_data(self.preset, "Classic"))
        self._apply_style(_apply_preset(StyleConfig(), name))
        self.changed.emit()

    def _pick_font_file(self) -> None:
        start = self.state.get("last_folder", "") or str(Path.home())
        path, _flt = QFileDialog.getOpenFileName(self, "Choose a font file", start,
                                                 "Font files (*.ttf *.otf *.ttc);;All files (*)")
        if not path:
            return
        self.state["last_folder"] = str(Path(path).parent)
        self._set_font_file(path)
        if self._font_file_family:
            self._font_family = self._font_file_family
            self.font_combo.blockSignals(True)
            self.font_combo.setCurrentFont(QFont(self._font_family))
            self.font_combo.blockSignals(False)
        self._changed()

    def _set_font_file(self, path: str) -> None:
        self._font_file = path or ""
        self._font_file_family = ""
        if path and Path(path).is_file():
            fid = QFontDatabase.addApplicationFont(path)
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    self._font_file_family = fams[0]
        if path:
            name = Path(path).name
            missing = "" if Path(path).is_file() else "  (file not found)"
            self.font_file_label.setText(f"Font file: {name}{missing}")
            self.font_file_label.setToolTip(path)
        else:
            self.font_file_label.setText("")
        self.font_file_row.setVisible(bool(path))

    def _clear_font_file(self) -> None:
        self._set_font_file("")
        self._changed()

    def _on_preview_lang(self, *_a) -> None:
        code = combo_data(self.preview_lang, "")
        if code and not self._applying:
            self.state["preview_language"] = str(code)
        self._update_preview()

    # ------------------------------------------------------------------ preview
    def set_languages(self, targets: list[str], spoken: str) -> None:
        had_targets = bool(self._targets)
        self._targets = list(targets)
        self._spoken = spoken or "auto"
        want = str(combo_data(self.preview_lang, "") or self.state.get("preview_language", ""))
        if self._targets and (not want or (want == "src" and not had_targets)):
            want = self._targets[0]   # preview the first translation by default
        self.preview_lang.blockSignals(True)
        self.preview_lang.clear()
        for code in self._targets:
            self.preview_lang.addItem(language_label(code), code)
        src_name = "auto-detected" if self._spoken == "auto" else languages.name(self._spoken)
        self.preview_lang.addItem(f"Original language ({src_name})", "src")
        idx = self.preview_lang.findData(want) if want else -1
        self.preview_lang.setCurrentIndex(idx if idx >= 0 else 0)
        self.preview_lang.blockSignals(False)
        self._update_preview()

    def set_frame(self, pixmap: Optional[QPixmap], width: int = 0, height: int = 0) -> None:
        self.preview.set_frame(pixmap, width, height)

    def _update_preview(self) -> None:
        if not hasattr(self, "preview"):
            return
        code = str(combo_data(self.preview_lang, "src") or "src")
        src_code = "en" if self._spoken in ("", "auto") else self._spoken
        if code == "src":
            text = sample_text(src_code)
            secondary = ""
            show = src_code
        else:
            text = sample_text(code)
            secondary = sample_text(src_code).split("\n")[0]
            show = code
        self.preview.set_text(text, secondary, languages.is_rtl(show))
        self.preview.set_style(self.current_style(), self._font_file_family)

    # ------------------------------------------------------------------ config
    def current_style(self) -> StyleConfig:
        return StyleConfig(
            preset=str(combo_data(self.preset, self._preset)),
            font=self._font_family,
            font_file=self._font_file,
            size_pct=self.size_spin.value(),
            bold=self.bold.isChecked(),
            italic=self.italic.isChecked(),
            primary_color=self.c_text.color(),
            outline_color=self.c_outline.color(),
            outline_width=self.outline.value(),
            shadow=self.shadow.value(),
            shadow_color=self.c_shadow.color(),
            shadow_opacity=self.shadow_opacity.value(),
            background=str(combo_data(self.background, "none")),
            box_color=self.c_box.color(),
            box_opacity=self.box_opacity.value(),
            box_padding=self.box_padding.value(),
            position=str(combo_data(self.position, "bottom")),
            margin_v_pct=self.margin_v.value(),
            margin_h_pct=self.margin_h.value(),
            bilingual=self.bilingual.isChecked(),
            secondary_size_pct=self.sec_size.value(),
            secondary_color=self.sec_color.color(),
        )

    def _apply_style(self, s: StyleConfig) -> None:
        was = self._applying
        self._applying = True
        try:
            self._preset = s.preset or "Classic"
            set_combo_data(self.preset, self._preset)
            self._font_family = s.font or "Arial"
            self.font_combo.blockSignals(True)
            self.font_combo.setCurrentFont(QFont(self._font_family))
            self.font_combo.blockSignals(False)
            self._set_font_file(s.font_file)
            self.size_spin.setValue(float(s.size_pct))
            self.bold.setChecked(bool(s.bold))
            self.italic.setChecked(bool(s.italic))
            self.c_text.set_color(s.primary_color)
            self.c_outline.set_color(s.outline_color)
            self.outline.setValue(float(s.outline_width))
            self.shadow.setValue(float(s.shadow))
            self.c_shadow.set_color(s.shadow_color)
            self.shadow_opacity.set_value(s.shadow_opacity)
            set_combo_data(self.background, s.background or "none")
            self.c_box.set_color(s.box_color)
            self.box_opacity.set_value(s.box_opacity)
            self.box_padding.setValue(float(s.box_padding))
            set_combo_data(self.position, s.position or "bottom")
            self.margin_v.setValue(float(s.margin_v_pct))
            self.margin_h.setValue(float(s.margin_h_pct))
            self.bilingual.setChecked(bool(s.bilingual))
            self.sec_size.setValue(float(s.secondary_size_pct))
            self.sec_color.set_color(s.secondary_color)
        finally:
            self._applying = was
        self._sync_enabled()
        self._update_preview()

    def apply(self, cfg: JobConfig) -> None:
        self._apply_style(cfg.style)

    def gather(self, cfg: JobConfig) -> None:
        cfg.style = self.current_style()
