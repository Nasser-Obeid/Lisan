"""Translation backends.

    tr = get_translator(cfg.translation, reporter)    # cheap: no model is loaded yet
    tr.needs_subprocess                                # True for local GPU backends
    translate_worker(items_dicts, "en", cfg_dict, cache_dir, reporter)   # subprocess entry point
"""
from __future__ import annotations

from .. import catalog, languages
from ..config import TranslationConfig, dataclass_from_dict
from ..models import TranslationItem
from ..progress import CancelToken, Reporter
from .base import Translator, TranslatorFatalError
from .cache import TranslationCache

_NEEDS = {
    "ollama": "The free Ollama app running on this computer (https://ollama.com)",
    "transformers": "The 'full' install: PyTorch + transformers + bitsandbytes + accelerate",
    "openai": "An API key (or a local OpenAI-compatible server such as LM Studio)",
    "nllb": "The 'full' install: PyTorch + transformers",
    "none": "",
}

_SUBPROCESS = {"ollama": False, "openai": False, "transformers": True, "nllb": True, "none": False}

BACKENDS: list[dict] = [
    {"id": e["id"], "label": e["label"], "description": e.get("description", ""),
     "suggested_models": [m["id"] for m in e.get("models", [])],
     "default_model": e.get("default_model", ""), "default_base_url": e.get("default_base_url", ""),
     "needs": _NEEDS.get(e["id"], ""), "needs_subprocess": _SUBPROCESS.get(e["id"], False)}
    for e in catalog.TRANSLATION_ENGINES
]


def backend_needs_subprocess(backend: str) -> bool:
    return _SUBPROCESS.get(backend, False)


def get_translator(cfg: TranslationConfig, reporter: Reporter | None = None) -> Translator:
    """Instantiate the backend for ``cfg.backend``. No model is loaded until ``load()``."""
    b = (cfg.backend or "").lower()
    if b == "ollama":
        from .ollama import OllamaTranslator
        return OllamaTranslator(cfg, reporter)
    if b in ("openai", "openai_compat", "api"):
        from .openai_compat import OpenAICompatTranslator
        return OpenAICompatTranslator(cfg, reporter)
    if b in ("transformers", "hf", "local"):
        from .transformers_llm import TransformersTranslator
        return TransformersTranslator(cfg, reporter)
    if b == "nllb":
        from .nllb import NLLBTranslator
        return NLLBTranslator(cfg, reporter)
    if b in ("none", ""):
        raise ValueError("Translation is turned off (backend 'none').")
    raise ValueError(f"Unknown translation backend '{cfg.backend}'. "
                     f"Choose one of: {', '.join(e['id'] for e in BACKENDS)}")


class _ScaledReporter(Reporter):
    """Maps a language's 0..1 progress onto its slice of the whole translation stage."""

    def __init__(self, inner: Reporter, index: int, total: int, label: str) -> None:
        self.inner, self.index, self.total, self.label = inner, index, max(1, total), label

    def stage(self, name: str, index: int, total: int) -> None:
        self.inner.stage(name, index, total)

    def progress(self, fraction: float, message: str = "") -> None:
        f = (self.index + max(0.0, min(1.0, fraction))) / self.total
        self.inner.progress(f, f"{self.label}: {message}" if message else self.label)

    def log(self, message: str, level: str = "info") -> None:
        self.inner.log(message, level)


def translate_languages(translator: Translator, items: list[TranslationItem], source_lang: str,
                        targets: list[str], cache_dir: str | None, reporter: Reporter,
                        cancel: CancelToken | None = None) -> dict[str, dict[int, list[str]]]:
    """Translate ``items`` into every target with an already-loaded translator (shared by the
    subprocess worker and the in-thread path). Uses/writes the per-language cache."""
    out: dict[str, dict[int, list[str]]] = {}
    n = len(targets)
    try:
        for i, lang in enumerate(targets):
            if cancel is not None:
                cancel.raise_if_cancelled()
            name = languages.name(lang)
            reporter.log(f"Translating to {name} ({i + 1}/{n})")
            translator.reporter = _ScaledReporter(reporter, i, n, name)
            cache = TranslationCache(cache_dir, lang) if cache_dir else None
            out[lang] = translator.translate(items, source_lang, lang, cancel=cancel, cache=cache)
        reporter.progress(1.0, "Translation finished")
    finally:
        translator.reporter = reporter
    return out


def items_to_dicts(items: list[TranslationItem]) -> list[dict]:
    return [{"sentence_id": it.sentence_id, "chunks": list(it.chunks)} for it in items]


def items_from_dicts(dicts: list[dict]) -> list[TranslationItem]:
    return [TranslationItem(sentence_id=int(d["sentence_id"]), chunks=[str(c) for c in d["chunks"]])
            for d in dicts]


def translate_worker(items_dicts: list[dict], source_lang: str, cfg_dict: dict, cache_dir: str,
                     reporter: Reporter) -> dict[str, dict[int, list[str]]]:
    """Subprocess entry point: loads the model ONCE, translates into every target language,
    writes the cache after each batch, unloads (in finally), returns {lang: {sid: [texts]}}."""
    cfg = dataclass_from_dict(TranslationConfig, cfg_dict)
    items = items_from_dicts(items_dicts)
    targets = [t for t in cfg.target_languages if t]
    translator = get_translator(cfg, reporter)
    try:
        translator.load()
        return translate_languages(translator, items, source_lang, targets, cache_dir, reporter)
    finally:
        try:
            translator.unload()
        except Exception:
            pass


__all__ = ["BACKENDS", "Translator", "TranslatorFatalError", "TranslationCache", "get_translator",
           "translate_worker", "translate_languages", "backend_needs_subprocess", "items_to_dicts",
           "items_from_dicts"]
