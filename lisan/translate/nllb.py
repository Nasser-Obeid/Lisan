"""NLLB-200 via transformers (runs inside a worker subprocess).

A dedicated translation model: fast and light, but it cannot follow instructions, so every
sentence is translated whole and then split with core.align.split_translation (fallback 2).
Licence: CC-BY-NC 4.0 (non-commercial use only).
"""
from __future__ import annotations

from .. import catalog, languages
from ..core import gpu
from ..models import TranslationItem
from ..progress import CancelToken
from .base import Translator, TranslatorFatalError, split_into_chunks
from .cache import TranslationCache, make_key
from .protocol import clean_segment, script_problem

_LICENSE_WARNED = False


class NLLBTranslator(Translator):
    needs_subprocess = True
    backend_id = "nllb"

    def __init__(self, cfg, reporter=None) -> None:
        super().__init__(cfg, reporter)
        self.model_id = (cfg.model or catalog.engine("nllb")["default_model"]).strip()
        self.model = None
        self.tok = None
        self.device = "cpu"
        self.batch = 16

    def load(self) -> None:
        global _LICENSE_WARNED
        if not _LICENSE_WARNED:
            _LICENSE_WARNED = True
            self.log("NLLB-200 is licensed CC-BY-NC 4.0: NON-COMMERCIAL use only.", "warning")
        try:
            import torch
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        except ImportError as e:
            raise TranslatorFatalError("NLLB needs PyTorch and transformers (the 'full' install). "
                                       f"Missing: {e.name}.") from e
        from ..core.hub import ensure_model
        from .transformers_llm import _dtype_kw
        path = ensure_model(self.model_id, self.reporter, required=["config.json"], label=self.model_id,
                            auto_weights=True)
        mps = getattr(torch.backends, "mps", None)
        if torch.cuda.is_available():
            self.device, dtype = "cuda", torch.float16
        elif mps is not None and mps.is_available():
            self.device, dtype = "mps", torch.float16
        else:
            self.device, dtype = "cpu", torch.float32
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = AutoModelForSeq2SeqLM.from_pretrained(path, **{_dtype_kw(): dtype}).to(self.device)
        self.model.eval()
        self.log(f"Loaded {self.model_id} on {self.device}.")

    def unload(self) -> None:
        self.model = None
        self.tok = None
        gpu.release_memory()

    def _codes(self, source_lang: str, target_lang: str) -> tuple[str, str]:
        src = languages.get(source_lang).nllb
        tgt = languages.get(target_lang).nllb
        if not tgt:
            raise TranslatorFatalError(f"NLLB does not support {languages.name(target_lang)}.")
        if not src:
            raise TranslatorFatalError(f"NLLB does not support the source language "
                                       f"{languages.name(source_lang)}.")
        return src, tgt

    def _lang_id(self, code: str) -> int:
        """Token id of an NLLB language code ("arb_Arab"). An unknown code would map to <unk>
        and silently produce text in a random language, so fail clearly instead."""
        tid = self.tok.convert_tokens_to_ids(code)
        if isinstance(tid, list):
            tid = tid[0] if tid else None
        unk = getattr(self.tok, "unk_token_id", None)
        if tid is None or (unk is not None and tid == unk):
            raise TranslatorFatalError(f"The NLLB tokenizer of {self.model_id} does not know the "
                                       f"language code '{code}'.")
        return int(tid)

    def _generate(self, texts: list[str], src: str, tgt: str) -> list[str]:
        import torch
        self._lang_id(src)
        self.tok.src_lang = src
        enc = self.tok(texts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        enc = {k: v.to(self.device) for k, v in enc.items() if k in ("input_ids", "attention_mask")}
        n_in = int(enc["input_ids"].shape[1])
        bos = self._lang_id(tgt)
        with torch.inference_mode():
            out = self.model.generate(**enc, forced_bos_token_id=bos,
                                      max_new_tokens=min(512, int(n_in * 2.2) + 16), num_beams=4)
        res = self.tok.batch_decode(out, skip_special_tokens=True)
        del out, enc
        return res

    def translate(self, items: list[TranslationItem], source_lang: str, target_lang: str,
                  cancel: CancelToken | None = None,
                  cache: TranslationCache | None = None) -> dict[int, list[str]]:
        if self.model is None:
            raise TranslatorFatalError("NLLB model is not loaded")
        src, tgt = self._codes(source_lang, target_lang)
        results: dict[int, list[str]] = {}
        keys: dict[int, str] = {}
        for it in items:
            if not it.chunks:
                results[it.sentence_id] = []
                continue
            if cache is not None:
                keys[it.sentence_id] = make_key(self.cfg, target_lang, it.chunks, source_lang)
                hit = cache.get(keys[it.sentence_id])
                if hit is not None and len(hit) == len(it.chunks):
                    results[it.sentence_id] = hit
        pending = [it for it in items if it.sentence_id not in results]
        total, done = len(items), len(items) - len(pending)
        p = 0
        while p < len(pending):
            if cancel is not None:
                cancel.raise_if_cancelled()
            batch = pending[p:p + self.batch]
            oom = False
            try:
                outs = self._generate([it.text for it in batch], src, tgt)
            except Exception as e:  # noqa: BLE001
                if not gpu.is_oom_error(e) or self.batch <= 1:
                    raise
                oom = True
            if oom:
                gpu.release_memory()
                self.batch = max(1, self.batch // 2)
                self.log(f"Out of memory: NLLB batch reduced to {self.batch}.", "warning")
                continue
            for it, raw in zip(batch, outs, strict=False):
                text = clean_segment(raw, target_lang, it.text)
                if not text or script_problem(it.text, text, target_lang):
                    self.log(f"NLLB output for sentence {it.sentence_id} looks wrong; keeping the "
                             "original text.", "warning")
                    results[it.sentence_id] = list(it.chunks)
                    continue
                results[it.sentence_id] = split_into_chunks(text, it.chunks, target_lang)
                if cache is not None:
                    cache.put(keys[it.sentence_id], results[it.sentence_id])
            if cache is not None:
                cache.save()
            p += len(batch)
            gpu.release_memory()
            self.reporter.progress((done + p) / total if total else 1.0, f"{done + p}/{total} sentences")
        return {it.sentence_id: results.get(it.sentence_id, list(it.chunks)) for it in items}
