"""Tab 4: "Timing" (advanced) - every SegmentationConfig field plus video encoding options."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ...config import JobConfig, OutputConfig, SegmentationConfig
from ..widgets.combos import combo_data, fill_combo, set_combo_data
from .common import dspin, form, hint, label, scrollable, spin

ENCODERS = [
    ("Auto", "auto"),
    ("NVIDIA NVENC", "h264_nvenc"),
    ("Apple VideoToolbox", "h264_videotoolbox"),
    ("Intel QSV", "h264_qsv"),
    ("AMD AMF", "h264_amf"),
    ("CPU x264", "libx264"),
]
ENCODER_PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow",
                   "slower", "veryslow"]


class TimingTab(QWidget):
    changed = Signal()

    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._applying = False

        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)
        root.addWidget(hint("These settings are for fine-tuning. The defaults follow professional "
                            "subtitling guidelines and work well for most videos."))

        # ---------------------------------------------------------------- layout of cues
        lay_box = QGroupBox("Subtitle size")
        f = form()
        self.max_chars = spin(0, 120, tip="The longest a subtitle line may be. 0 picks a good value "
                                          "for each language (e.g. 42 for English, 18 for Chinese).")
        f.addRow(label("Max characters per line (0 = automatic per language)", self.max_chars.toolTip()),
                 self.max_chars)
        self.max_lines = spin(1, 4, tip="How many lines a subtitle may have. 2 is standard.")
        f.addRow(label("Max lines", self.max_lines.toolTip()), self.max_lines)
        self.reading = dspin(0.0, 40.0, 0.5, 1, tip="How fast viewers are expected to read. "
                                                    "Subtitles stay on screen long enough for "
                                                    "this speed. 0 picks a value per language.")
        f.addRow(label("Reading speed (characters/s, 0 = automatic)", self.reading.toolTip()), self.reading)
        lay_box.setLayout(f)
        root.addWidget(lay_box)

        # ---------------------------------------------------------------- timing
        t_box = QGroupBox("Timing")
        tf = form()
        mm = QHBoxLayout()
        self.min_dur = dspin(0.2, 10.0, 0.1, 2, " s", "The shortest time a subtitle stays on screen.")
        self.max_dur = dspin(1.0, 30.0, 0.5, 2, " s", "The longest time one subtitle stays on "
                                                      "screen before it's split.")
        mm.addWidget(self.min_dur)
        mm.addWidget(QLabel("to"))
        mm.addWidget(self.max_dur)
        mm.addStretch(1)
        tf.addRow(label("Min / max time on screen (s)", "How long each subtitle may stay on screen."), mm)
        self.lead_in = dspin(0.0, 2.0, 0.01, 2, " s", "Show each subtitle this much before the "
                                                      "words are spoken, so eyes can catch up.")
        tf.addRow(label("Show before speech (s)", self.lead_in.toolTip()), self.lead_in)
        self.linger = dspin(0.0, 3.0, 0.05, 2, " s", "Keep each subtitle up this long after the "
                                                     "last word, so viewers can finish reading.")
        tf.addRow(label("Keep after speech (s)", self.linger.toolTip()), self.linger)
        self.close_gap = dspin(0.0, 3.0, 0.05, 2, " s", "If the gap between two subtitles is "
                                                        "shorter than this, the first one stays up "
                                                        "until the next appears. Prevents flicker.")
        tf.addRow(label("Close gaps shorter than (s)", self.close_gap.toolTip()), self.close_gap)
        self.min_gap = dspin(0.0, 1.0, 0.001, 3, " s", "A tiny blank between two subtitles so the "
                                                       "change is visible (about 2 frames).")
        tf.addRow(label("Minimum gap between subtitles (s)", self.min_gap.toolTip()), self.min_gap)
        t_box.setLayout(tf)
        root.addWidget(t_box)

        # ---------------------------------------------------------------- sentences
        s_box = QGroupBox("Splitting")
        sf = form()
        self.chunk_pause = dspin(0.1, 10.0, 0.1, 2, " s", "When the speaker pauses this long, the "
                                                          "next words start a new subtitle.")
        sf.addRow(label("New subtitle after a pause of (s)", self.chunk_pause.toolTip()), self.chunk_pause)
        self.sentence_pause = dspin(0.2, 30.0, 0.1, 2, " s", "When the speaker pauses this long, "
                                                             "the next words count as a new "
                                                             "sentence (translation works per "
                                                             "sentence).")
        sf.addRow(label("New sentence after a pause of (s)", self.sentence_pause.toolTip()), self.sentence_pause)
        self.max_words = spin(10, 300, 5, tip="Safety limit for people who talk without ever "
                                              "pausing: a sentence is cut after this many words.")
        sf.addRow(label("Max words per sentence", self.max_words.toolTip()), self.max_words)
        s_box.setLayout(sf)
        root.addWidget(s_box)

        brow = QHBoxLayout()
        brow.addStretch(1)
        self.restore = QPushButton("Restore defaults")
        self.restore.setToolTip("Put all timing settings back to the recommended values.")
        brow.addWidget(self.restore)
        root.addLayout(brow)

        # ---------------------------------------------------------------- encoding
        e_box = QGroupBox("Video encoding")
        ef = form()
        self.encoder = QComboBox()
        fill_combo(self.encoder, ENCODERS)
        self.encoder.setToolTip("Used when burning subtitles into a video. “Auto” uses your "
                                "graphics card's fast encoder when available, otherwise the CPU.")
        ef.addRow(label("Encoder", self.encoder.toolTip()), self.encoder)
        self.crf = spin(0, 51, tip="Picture quality of burned videos. 18 looks the same as the "
                                   "original; 23 makes smaller files. Lower = better and bigger.")
        ef.addRow(label("Quality (CRF, lower = better)", self.crf.toolTip()), self.crf)
        self.enc_preset = QComboBox()
        fill_combo(self.enc_preset, [(p, p) for p in ENCODER_PRESETS])
        self.enc_preset.setToolTip("Slower presets make slightly smaller files at the same quality.")
        ef.addRow(label("Preset", self.enc_preset.toolTip()), self.enc_preset)
        e_box.setLayout(ef)
        root.addWidget(e_box)

        # ---------------------------------------------------------------- files
        x_box = QGroupBox("Files")
        xv = QVBoxLayout(x_box)
        self.rtl_marks = QCheckBox("Fix punctuation placement in right-to-left subtitles")
        self.rtl_marks.setToolTip("Adds invisible direction marks to Arabic, Hebrew, Persian and "
                                  "Urdu lines so full stops and question marks appear on the "
                                  "correct side.")
        self.keep_work = QCheckBox("Keep work files so an interrupted job can resume")
        self.keep_work.setToolTip("Keeps the transcript and translations in a hidden “.lisan” "
                                  "folder inside the output folder. Re-running a video then skips "
                                  "the work that's already done.")
        xv.addWidget(self.rtl_marks)
        xv.addWidget(self.keep_work)
        root.addWidget(x_box)
        root.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(inner))

        for w in (self.max_chars, self.max_lines, self.reading, self.min_dur, self.max_dur,
                  self.lead_in, self.linger, self.close_gap, self.min_gap, self.chunk_pause,
                  self.sentence_pause, self.max_words, self.crf):
            w.valueChanged.connect(self._emit)
        for c in (self.encoder, self.enc_preset):
            c.currentIndexChanged.connect(self._emit)
        for cb in (self.rtl_marks, self.keep_work):
            cb.toggled.connect(self._emit)
        self.restore.clicked.connect(self._restore_defaults)
        self.apply(JobConfig())

    def _emit(self, *_a) -> None:
        if not self._applying:
            self.changed.emit()

    def _restore_defaults(self) -> None:
        self._apply_segmentation(SegmentationConfig())
        self.changed.emit()

    def _apply_segmentation(self, s: SegmentationConfig) -> None:
        was = self._applying
        self._applying = True
        try:
            self.max_chars.setValue(int(s.max_chars_per_line))
            self.max_lines.setValue(int(s.max_lines))
            self.reading.setValue(float(s.reading_speed_cps))
            self.min_dur.setValue(float(s.min_cue_duration))
            self.max_dur.setValue(float(s.max_cue_duration))
            self.lead_in.setValue(float(s.lead_in))
            self.linger.setValue(float(s.linger))
            self.close_gap.setValue(float(s.close_gap))
            self.min_gap.setValue(float(s.min_gap))
            self.chunk_pause.setValue(float(s.chunk_pause))
            self.sentence_pause.setValue(float(s.sentence_pause))
            self.max_words.setValue(int(s.max_sentence_words))
        finally:
            self._applying = was

    def apply(self, cfg: JobConfig) -> None:
        self._applying = True
        try:
            self._apply_segmentation(cfg.segmentation)
            o: OutputConfig = cfg.output
            set_combo_data(self.encoder, o.video_encoder or "auto")
            self.crf.setValue(int(o.quality_crf))
            set_combo_data(self.enc_preset, o.encoder_preset or "medium")
            self.rtl_marks.setChecked(o.rtl_marks)
            self.keep_work.setChecked(o.keep_work_files)
        finally:
            self._applying = False

    def gather(self, cfg: JobConfig) -> None:
        s = cfg.segmentation
        s.max_chars_per_line = self.max_chars.value()
        s.max_lines = self.max_lines.value()
        s.reading_speed_cps = self.reading.value()
        s.min_cue_duration = self.min_dur.value()
        s.max_cue_duration = self.max_dur.value()
        s.lead_in = self.lead_in.value()
        s.linger = self.linger.value()
        s.close_gap = self.close_gap.value()
        s.min_gap = self.min_gap.value()
        s.chunk_pause = self.chunk_pause.value()
        s.sentence_pause = self.sentence_pause.value()
        s.max_sentence_words = self.max_words.value()
        o = cfg.output
        o.video_encoder = str(combo_data(self.encoder, "auto"))
        o.quality_crf = self.crf.value()
        o.encoder_preset = str(combo_data(self.enc_preset, "medium"))
        o.rtl_marks = self.rtl_marks.isChecked()
        o.keep_work_files = self.keep_work.isChecked()
