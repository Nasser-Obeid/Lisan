"""Tab 2: "Models" - transcription (Whisper) and translation engine settings."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from ... import catalog
from ...config import JobConfig, TranscriptionConfig, TranslationConfig
from .. import theme
from ..logic import provider_for_url, whisper_description
from ..threads import start_thread
from ..widgets.collapsible import CollapsibleSection
from ..widgets.combos import ModelCombo, combo_data, fill_combo, set_combo_data
from .common import dspin, form, hint, label, scrollable, spin

DEFAULT_OLLAMA_URL = catalog.engine("ollama").get("default_base_url") or "http://localhost:11434"
ENGINE_IDS = [e["id"] for e in catalog.TRANSLATION_ENGINES]


def _engine_models(engine_id: str) -> list[tuple[str, str]]:
    return [(m["id"], m.get("label") or m["id"]) for m in catalog.engine(engine_id).get("models", [])]


class ModelsTab(QWidget):
    changed = Signal()
    engine_changed = Signal(str)

    def __init__(self, state: dict, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self._applying = False
        self._none_values = ("", "")
        self._ollama_check_id = 0
        self._installed_ollama: list[str] = []

        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_transcription())
        root.addWidget(self._build_translation())
        root.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(inner))
        self.apply(JobConfig())

    # ================================================================== transcription
    def _build_transcription(self) -> QGroupBox:
        box = QGroupBox("Transcription (speech to text)")
        v = QVBoxLayout(box)
        f = form()

        self.w_model = ModelCombo()
        self.w_model.set_models([(m["id"], m["label"]) for m in catalog.WHISPER_MODELS])
        self.w_model.setToolTip("The Whisper speech-recognition model. Bigger is more accurate but "
                                "slower and needs more GPU memory. You can also type any "
                                "faster-whisper model name, Hugging Face id or local folder.")
        f.addRow(label("Model"), self.w_model)
        self.w_model_desc = hint("")
        f.addRow("", self.w_model_desc)

        self.w_device = QComboBox()
        fill_combo(self.w_device, [("Auto", "auto"), ("NVIDIA GPU (CUDA)", "cuda"), ("CPU", "cpu")])
        self.w_device.setToolTip("Where to run the model. “Auto” uses your NVIDIA graphics card if "
                                 "it works and otherwise the processor (CPU, much slower).")
        f.addRow(label("Device"), self.w_device)

        self.w_terms = QLineEdit()
        self.w_terms.setPlaceholderText("e.g. Harris County, DaVinci Resolve, Ahmed")
        self.w_terms.setToolTip("Names, places, brands or jargon said in the video, separated by "
                                "commas. Helps the model spell them correctly.")
        f.addRow(label("Names & terms (optional)"), self.w_terms)

        self.w_fast = QCheckBox("Fast mode (batched, slightly less accurate)")
        self.w_fast.setToolTip("Processes several pieces of audio at once. Much faster on a good "
                               "GPU, with slightly less precise timing and wording.")
        f.addRow("", self.w_fast)

        self.w_punct = QComboBox()
        fill_combo(self.w_punct, [("Auto", "auto"), ("Always", "always"), ("Off", "off")])
        self.w_punct.setToolTip("Whisper sometimes forgets full stops and commas in fast or noisy "
                                "speech, which makes subtitles split badly. “Auto” fixes only the "
                                "parts that need it; “Always” runs on everything.")
        f.addRow(label("Fix missing punctuation"), self.w_punct)

        self.w_review = QCheckBox("Let me review and edit the transcript before translating")
        self.w_review.setToolTip("Pauses after speech recognition so you can fix mistakes "
                                 "(names, misheard words) before anything is translated.")
        f.addRow("", self.w_review)
        v.addLayout(f)

        adv = CollapsibleSection("Advanced")
        af = form()
        self.w_compute = QComboBox()
        fill_combo(self.w_compute, [("Auto (best that fits)", "auto"), ("float16 (GPU)", "float16"),
                                    ("int8_float16 (GPU, less memory)", "int8_float16"),
                                    ("int8 (least memory)", "int8"), ("float32 (CPU, slow)", "float32")])
        self.w_compute.setToolTip("Number precision. “Auto” picks the best one that fits in your "
                                  "GPU memory and falls back automatically.")
        af.addRow(label("Precision"), self.w_compute)
        self.w_beam = spin(1, 10, tip="How many alternatives Whisper considers. 5 is accurate; 1 is faster.")
        af.addRow(label("Beam size"), self.w_beam)
        self.w_batch = spin(1, 64, tip="How many audio pieces Fast mode processes at once. Lower "
                                       "it if you run out of GPU memory.")
        af.addRow(label("Fast mode batch size"), self.w_batch)
        self.w_vad = QCheckBox("Skip silence and music (voice detection)")
        self.w_vad.setToolTip("Finds the parts with speech first. Prevents made-up text during "
                              "silence or music. Recommended.")
        af.addRow("", self.w_vad)
        self.w_vad_thr = dspin(0.05, 0.95, 0.05, 2, tip="How sure voice detection must be that "
                                                         "someone is speaking. Lower catches quiet "
                                                         "speech; higher ignores more noise.")
        af.addRow(label("Voice detection sensitivity"), self.w_vad_thr)
        self.w_vad_sil = spin(50, 5000, 50, " ms", "A pause must be at least this long to count as silence.")
        af.addRow(label("Minimum silence"), self.w_vad_sil)
        self.w_vad_pad = spin(0, 2000, 50, " ms", "Extra audio kept around each speech part so "
                                                  "word beginnings and endings aren't cut.")
        af.addRow(label("Speech padding"), self.w_vad_pad)
        self.w_cleanup = QCheckBox("Clean up audio first (remove rumble, even out volume)")
        self.w_cleanup.setToolTip("Filters low rumble and normalises loudness before recognition. "
                                  "Helps with quiet or uneven recordings.")
        af.addRow("", self.w_cleanup)
        self.w_punct_model = QLineEdit()
        self.w_punct_model.setToolTip("The Hugging Face model used to restore punctuation.")
        af.addRow(label("Punctuation model"), self.w_punct_model)
        adv.set_content_layout(af)
        v.addWidget(adv)

        self.w_model.model_changed.connect(self._update_whisper_desc)
        for w in (self.w_device, self.w_punct, self.w_compute):
            w.currentIndexChanged.connect(self._emit)
        for w in (self.w_fast, self.w_review, self.w_vad, self.w_cleanup):
            w.toggled.connect(self._emit)
        for w in (self.w_beam, self.w_batch, self.w_vad_thr, self.w_vad_sil, self.w_vad_pad):
            w.valueChanged.connect(self._emit)
        for w in (self.w_terms, self.w_punct_model):
            w.textChanged.connect(self._emit)
        self.w_fast.toggled.connect(lambda on: self.w_batch.setEnabled(on))
        self.w_vad.toggled.connect(self._sync_vad)
        return box

    def _sync_vad(self, on: bool) -> None:
        for w in (self.w_vad_thr, self.w_vad_sil, self.w_vad_pad):
            w.setEnabled(on)
        self._emit()

    def _update_whisper_desc(self, model_id: str = "") -> None:
        mid = model_id or self.w_model.current_id()
        entry = next((m for m in catalog.WHISPER_MODELS if m["id"] == mid), None)
        self.w_model_desc.setText(whisper_description(entry))
        self._emit()

    # ================================================================== translation
    def _build_translation(self) -> QGroupBox:
        box = QGroupBox("Translation")
        v = QVBoxLayout(box)
        v.setSpacing(8)
        f = form()
        self.engine = QComboBox()
        fill_combo(self.engine, [(e["label"], e["id"]) for e in catalog.TRANSLATION_ENGINES])
        self.engine.setToolTip("The AI that translates your subtitles. Ollama runs free on your "
                               "own computer; a Cloud API needs an account and an API key.")
        f.addRow(label("Engine"), self.engine)
        self.engine_desc = hint("")
        f.addRow("", self.engine_desc)
        v.addLayout(f)

        self.stack = QStackedWidget()
        self._pages: dict[str, int] = {}
        builders = {"ollama": self._page_ollama, "transformers": self._page_transformers,
                    "openai": self._page_cloud, "nllb": self._page_nllb, "none": self._page_none}
        for eid in ENGINE_IDS:
            page = builders.get(eid, self._page_none)()
            self._pages[eid] = self.stack.addWidget(page)
        v.addWidget(self.stack)

        # shared fields
        self.shared = QWidget()
        sf = form()
        sf.setContentsMargins(0, 6, 0, 0)
        self.t_context = QLineEdit()
        self.t_context.setPlaceholderText("e.g. A cooking show about Moroccan food, friendly tone")
        self.t_context.setToolTip("One sentence about the video: topic, tone, who is speaking. "
                                  "The AI uses it to choose the right words.")
        sf.addRow(label("What is the video about? (helps accuracy)"), self.t_context)
        self.t_glossary = QPlainTextEdit()
        self.t_glossary.setPlaceholderText("One per line:  source term = translation")
        self.t_glossary.setToolTip("Force how certain words are translated, one per line, e.g.\n"
                                   "subscribe = اشترك\nLisan = Lisan (keep as is)")
        self.t_glossary.setFixedHeight(72)
        sf.addRow(label("Glossary"), self.t_glossary)
        self.t_instr = QPlainTextEdit()
        self.t_instr.setPlaceholderText("e.g. Keep it casual. Don't translate the channel name.")
        self.t_instr.setToolTip("Anything else the translator should follow, in plain words.")
        self.t_instr.setFixedHeight(52)
        sf.addRow(label("Extra instructions"), self.t_instr)
        self.t_refine = QCheckBox("Proofreading pass (slower, higher quality)")
        self.t_refine.setToolTip("After translating, the AI reads its own translation again and "
                                 "fixes awkward or wrong phrases. Takes about twice as long.")
        sf.addRow("", self.t_refine)

        adv = CollapsibleSection("Advanced")
        af = form()
        self.t_batch = spin(1, 64, tip="How many sentences are sent to the AI at once. Lower is "
                                       "safer for small models; higher is faster.")
        af.addRow(label("Batch size (sentences)"), self.t_batch)
        self.t_temp = dspin(0.0, 2.0, 0.05, 2, tip="Creativity. Keep it low (0.1) for faithful translations.")
        af.addRow(label("Temperature"), self.t_temp)
        self.t_ctx = spin(0, 20, tip="How many previous sentences the AI sees for context.")
        af.addRow(label("Context sentences"), self.t_ctx)
        self.t_retries = spin(0, 10, tip="How many times to retry a batch whose answer was unusable.")
        af.addRow(label("Retries"), self.t_retries)
        self.t_timeout = spin(10, 3600, 10, " s", "How long to wait for one answer from a server.")
        af.addRow(label("Request timeout"), self.t_timeout)
        adv.set_content_layout(af)

        sv = QVBoxLayout(self.shared)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.addLayout(sf)
        sv.addWidget(adv)
        v.addWidget(self.shared)

        self.engine.currentIndexChanged.connect(self._on_engine)
        for w in (self.t_context,):
            w.textChanged.connect(self._emit)
        for w in (self.t_glossary, self.t_instr):
            w.textChanged.connect(self._emit)
        self.t_refine.toggled.connect(self._emit)
        for w in (self.t_batch, self.t_temp, self.t_ctx, self.t_retries, self.t_timeout):
            w.valueChanged.connect(self._emit)
        return box

    # ------------------------------------------------------------------ engine pages
    def _page_ollama(self) -> QWidget:
        page = QWidget()
        f = form()
        f.setContentsMargins(0, 0, 0, 0)
        self.o_url = QLineEdit()
        self.o_url.setPlaceholderText(DEFAULT_OLLAMA_URL)
        self.o_url.setToolTip("Where Ollama is running. Leave empty for this computer "
                              f"({DEFAULT_OLLAMA_URL}).")
        f.addRow(label("Server"), self.o_url)
        row = QHBoxLayout()
        self.o_model = ModelCombo()
        self.o_model.set_models(_engine_models("ollama"))
        self.o_model.setToolTip("The Ollama model to translate with. If it isn't installed yet, "
                                "Ollama downloads it the first time (several GB).")
        self.o_refresh = QPushButton("↻ Refresh installed models")
        self.o_refresh.setToolTip("Ask Ollama which models you already have installed.")
        row.addWidget(self.o_model, 1)
        row.addWidget(self.o_refresh)
        f.addRow(label("Model"), row)
        self.o_status = QLabel()
        self.o_status.setTextFormat(Qt.TextFormat.RichText)
        self.o_status.setOpenExternalLinks(True)
        self.o_status.setWordWrap(True)
        f.addRow("", self.o_status)
        page.setLayout(f)
        self._set_ollama_status(None)

        self.o_url.editingFinished.connect(self.check_ollama)
        self.o_url.textChanged.connect(self._emit)
        self.o_model.model_changed.connect(self._emit)
        self.o_refresh.clicked.connect(self.refresh_ollama_models)
        return page

    def _page_transformers(self) -> QWidget:
        page = QWidget()
        f = form()
        f.setContentsMargins(0, 0, 0, 0)
        self.tf_model = ModelCombo()
        self.tf_model.set_models(_engine_models("transformers"))
        self.tf_model.setToolTip("Any Hugging Face chat model id. It downloads the first time.")
        f.addRow(label("Model"), self.tf_model)
        self.tf_quant = QComboBox()
        fill_combo(self.tf_quant, [("4-bit (least VRAM)", "4bit"), ("8-bit", "8bit"), ("Full", "none")])
        self.tf_quant.setToolTip("Compresses the model so it fits in less GPU memory. 4-bit is "
                                 "nearly as good and needs about a quarter of the memory.")
        f.addRow(label("Precision"), self.tf_quant)
        page.setLayout(f)
        self.tf_model.model_changed.connect(self._emit)
        self.tf_quant.currentIndexChanged.connect(self._emit)
        return page

    def _page_cloud(self) -> QWidget:
        page = QWidget()
        f = form()
        f.setContentsMargins(0, 0, 0, 0)
        self.c_provider = QComboBox()
        fill_combo(self.c_provider, [(p["label"], p["id"]) for p in catalog.OPENAI_PRESETS])
        self.c_provider.setToolTip("Choose your provider to fill in the address and suggested models.")
        f.addRow(label("Provider"), self.c_provider)
        self.c_url = QLineEdit()
        self.c_url.setPlaceholderText("https://api.example.com/v1")
        self.c_url.setToolTip("The provider's OpenAI-compatible API address.")
        f.addRow(label("Base URL"), self.c_url)
        krow = QHBoxLayout()
        self.c_key = QLineEdit()
        self.c_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.c_key.setPlaceholderText("Paste your API key")
        self.c_key.setToolTip("Your secret key from the provider's website. It is stored only in "
                              "your settings file on this computer.")
        self.c_show = QToolButton()
        self.c_show.setText("Show")
        self.c_show.setCheckable(True)
        self.c_show.setToolTip("Show or hide the key.")
        krow.addWidget(self.c_key, 1)
        krow.addWidget(self.c_show)
        f.addRow(label("API key"), krow)
        self.c_model = ModelCombo()
        self.c_model.setToolTip("The model name exactly as your provider writes it.")
        f.addRow(label("Model"), self.c_model)
        f.addRow("", hint("🔒 Your audio never leaves your computer; only the transcript text is sent."))
        page.setLayout(f)

        self.c_provider.currentIndexChanged.connect(self._on_provider)
        self.c_show.toggled.connect(lambda on: (
            self.c_key.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password),
            self.c_show.setText("Hide" if on else "Show")))
        self.c_url.textChanged.connect(self._emit)
        self.c_key.textChanged.connect(self._emit)
        self.c_model.model_changed.connect(self._emit)
        return page

    def _page_nllb(self) -> QWidget:
        page = QWidget()
        f = form()
        f.setContentsMargins(0, 0, 0, 0)
        self.n_model = ModelCombo()
        self.n_model.set_models(_engine_models("nllb"))
        self.n_model.setToolTip("Bigger NLLB models translate better but need more memory.")
        f.addRow(label("Model"), self.n_model)
        warn = QLabel("⚠ NLLB's licence (CC-BY-NC 4.0) allows non-commercial use only. Don't use "
                      "it for monetised videos, sponsored content or client work.")
        warn.setObjectName("warning")
        warn.setWordWrap(True)
        f.addRow("", warn)
        page.setLayout(f)
        self.n_model.model_changed.connect(self._emit)
        return page

    def _page_none(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(hint("No translation: Lisan only transcribes, so your subtitles stay in the "
                         "spoken language. Choose an engine above to translate."))
        return page

    # ------------------------------------------------------------------ engine events
    def _emit(self, *_a) -> None:
        if not self._applying:
            self.changed.emit()

    def backend(self) -> str:
        return str(combo_data(self.engine, "ollama"))

    def _on_engine(self, *_a) -> None:
        eid = self.backend()
        self.stack.setCurrentIndex(self._pages.get(eid, 0))
        self.engine_desc.setText(catalog.engine(eid).get("description", ""))
        self.shared.setVisible(eid != "none")
        if eid == "ollama" and not self._applying:
            self.check_ollama()
        if not self._applying:
            self.engine_changed.emit(eid)
            self.changed.emit()

    def _on_provider(self, *_a) -> None:
        pid = str(combo_data(self.c_provider, "custom"))
        preset = next((p for p in catalog.OPENAI_PRESETS if p["id"] == pid), None)
        if preset is None:
            return
        self.c_model.set_models([(m, m) for m in preset.get("models", [])])
        if self._applying:
            return
        if preset.get("base_url"):
            self.c_url.setText(preset["base_url"])
        elif pid == "custom":
            self.c_url.clear()
        if preset.get("models"):
            self.c_model.set_current_id(preset["models"][0])
        self.changed.emit()

    # ------------------------------------------------------------------ ollama status
    def ollama_url(self) -> str:
        return self.o_url.text().strip() or DEFAULT_OLLAMA_URL

    def _set_ollama_status(self, running: bool | None, detail: str = "") -> None:
        c = theme.colors()
        if running is None:
            self.o_status.setText(f'<span style="color:{c["muted"]}">●</span> Checking Ollama…'
                                  if detail == "checking" else
                                  f'<span style="color:{c["muted"]}">●</span> Ollama status unknown')
        elif running:
            extra = f" · {html.escape(detail)}" if detail else ""
            self.o_status.setText(f'<span style="color:{c["success"]}">●</span> Ollama is running{extra}')
        else:
            self.o_status.setText(
                f'<span style="color:{c["danger"]}">●</span> Ollama is not running. '
                f'<a href="https://ollama.com">Get Ollama</a> (free), install it and open it, then '
                f'click Refresh.')

    def check_ollama(self) -> None:
        url = self.ollama_url()
        self._ollama_check_id += 1
        my_id = self._ollama_check_id
        self._set_ollama_status(None, "checking")

        def work():
            from ...translate.ollama import is_running
            return bool(is_running(url))

        def done(ok):
            if my_id == self._ollama_check_id:
                self._set_ollama_status(ok)

        def failed(_tb, _e):
            if my_id == self._ollama_check_id:
                self._set_ollama_status(False)

        start_thread(work, done, failed)

    def refresh_ollama_models(self) -> None:
        url = self.ollama_url()
        self._ollama_check_id += 1
        my_id = self._ollama_check_id
        self.o_refresh.setEnabled(False)
        self._set_ollama_status(None, "checking")

        def work():
            from ...translate.ollama import list_models
            return list(list_models(url) or [])

        def done(models):
            self.o_refresh.setEnabled(True)
            if my_id != self._ollama_check_id:
                return
            self._installed_ollama = [str(m) for m in models]
            self._fill_ollama_models()
            n = len(self._installed_ollama)
            self._set_ollama_status(True, f"{n} model{'s' if n != 1 else ''} installed" if n else
                                    "no models installed yet (the chosen one downloads on first use)")

        def failed(_tb, _e):
            self.o_refresh.setEnabled(True)
            if my_id == self._ollama_check_id:
                self._set_ollama_status(False)

        start_thread(work, done, failed)

    def _fill_ollama_models(self) -> None:
        suggested = _engine_models("ollama")
        installed = set(self._installed_ollama)
        items: list[tuple[str, str]] = []
        for name in self._installed_ollama:
            label_ = next((l for i, l in suggested if i == name), name)
            items.append((name, f"{label_}  ✓ installed"))
        items += [(i, l) for i, l in suggested if i not in installed]
        self.o_model.set_models(items)

    # ------------------------------------------------------------------ memory
    def _page_values(self, eid: str) -> tuple[str, str]:
        if eid == "ollama":
            return self.o_model.current_id(), self.o_url.text().strip()
        if eid == "transformers":
            return self.tf_model.current_id(), ""
        if eid == "openai":
            return self.c_model.current_id(), self.c_url.text().strip()
        if eid == "nllb":
            return self.n_model.current_id(), ""
        return self._none_values

    def _set_page_values(self, eid: str, model: str, base_url: str) -> None:
        if eid == "ollama":
            self.o_model.set_current_id(model)
            self.o_url.setText(base_url)
        elif eid == "transformers":
            self.tf_model.set_current_id(model)
        elif eid == "openai":
            set_combo_data(self.c_provider, provider_for_url(base_url, catalog.OPENAI_PRESETS))
            self._on_provider()
            self.c_url.setText(base_url)
            self.c_model.set_current_id(model)
        elif eid == "nllb":
            self.n_model.set_current_id(model)
        else:
            self._none_values = (model, base_url)

    def engine_memory(self) -> dict:
        mem = dict(self.state.get("engine_memory") or {})
        for eid in ENGINE_IDS:
            if eid == "none":
                continue
            model, url = self._page_values(eid)
            mem[eid] = {"model": model, "base_url": url}
        return mem

    # ------------------------------------------------------------------ config
    def apply(self, cfg: JobConfig) -> None:
        self._applying = True
        try:
            t: TranscriptionConfig = cfg.transcription
            self.w_model.set_current_id(t.model)
            set_combo_data(self.w_device, t.device)
            self.w_terms.setText(t.names_and_terms)
            self.w_fast.setChecked(t.batched)
            self.w_batch.setValue(int(t.batch_size))
            self.w_batch.setEnabled(t.batched)
            set_combo_data(self.w_punct, t.punctuation)
            self.w_review.setChecked(cfg.review_transcript)
            set_combo_data(self.w_compute, t.compute_type)
            self.w_beam.setValue(int(t.beam_size))
            self.w_vad.setChecked(t.vad)
            self.w_vad_thr.setValue(float(t.vad_threshold))
            self.w_vad_sil.setValue(int(t.vad_min_silence_ms))
            self.w_vad_pad.setValue(int(t.vad_speech_pad_ms))
            self._sync_vad(t.vad)
            self.w_cleanup.setChecked(t.audio_cleanup)
            self.w_punct_model.setText(t.punctuation_model)
            self._update_whisper_desc(t.model)

            tr: TranslationConfig = cfg.translation
            backend = tr.backend if tr.backend in ENGINE_IDS else "ollama"
            memory = self.state.get("engine_memory") or {}
            for eid in ENGINE_IDS:
                if eid == backend:
                    continue
                mem = memory.get(eid) if isinstance(memory.get(eid), dict) else {}
                default_model = catalog.engine(eid).get("default_model", "")
                default_url = "" if eid == "ollama" else catalog.engine(eid).get("default_base_url", "")
                self._set_page_values(eid, mem.get("model", default_model) if mem else default_model,
                                      mem.get("base_url", default_url) if mem else default_url)
            self._set_page_values(backend, tr.model, tr.base_url)
            self.c_key.setText(tr.api_key)
            set_combo_data(self.tf_quant, tr.quantization)
            set_combo_data(self.engine, backend)
            self._on_engine()
            self.t_context.setText(tr.video_context)
            self.t_glossary.setPlainText(tr.glossary)
            self.t_instr.setPlainText(tr.custom_instructions)
            self.t_refine.setChecked(tr.refine)
            self.t_batch.setValue(int(tr.batch_size))
            self.t_temp.setValue(float(tr.temperature))
            self.t_ctx.setValue(int(tr.context_sentences))
            self.t_retries.setValue(int(tr.max_retries))
            self.t_timeout.setValue(int(tr.request_timeout))
        finally:
            self._applying = False

    def gather(self, cfg: JobConfig) -> None:
        t = cfg.transcription
        t.model = self.w_model.current_id()
        t.device = str(combo_data(self.w_device, "auto"))
        t.names_and_terms = self.w_terms.text().strip()
        t.batched = self.w_fast.isChecked()
        t.batch_size = self.w_batch.value()
        t.punctuation = str(combo_data(self.w_punct, "auto"))
        t.compute_type = str(combo_data(self.w_compute, "auto"))
        t.beam_size = self.w_beam.value()
        t.vad = self.w_vad.isChecked()
        t.vad_threshold = self.w_vad_thr.value()
        t.vad_min_silence_ms = self.w_vad_sil.value()
        t.vad_speech_pad_ms = self.w_vad_pad.value()
        t.audio_cleanup = self.w_cleanup.isChecked()
        t.punctuation_model = self.w_punct_model.text().strip()
        cfg.review_transcript = self.w_review.isChecked()

        tr = cfg.translation
        tr.backend = self.backend()
        tr.model, tr.base_url = self._page_values(tr.backend)
        tr.api_key = self.c_key.text().strip()
        tr.quantization = str(combo_data(self.tf_quant, "4bit"))
        tr.video_context = self.t_context.text().strip()
        tr.glossary = self.t_glossary.toPlainText()
        tr.custom_instructions = self.t_instr.toPlainText()
        tr.refine = self.t_refine.isChecked()
        tr.batch_size = self.t_batch.value()
        tr.temperature = self.t_temp.value()
        tr.context_sentences = self.t_ctx.value()
        tr.max_retries = self.t_retries.value()
        tr.request_timeout = self.t_timeout.value()

