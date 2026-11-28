"""Local Hugging Face chat model via transformers (runs inside a worker subprocess).

CUDA: bitsandbytes 4-bit nf4 (or 8-bit), whole model on GPU 0 (device_map={"": 0}). If it does
not fit, GPU + CPU offload (device_map="auto" + max_memory) with a warning that it is slow.
Apple Silicon: float16 on MPS (bitsandbytes is not available on macOS). CPU: float32.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re

from .. import catalog
from ..core import gpu
from .base import TranslatorFatalError
from .protocol import LLMTranslator

_GB = 2 ** 30


def _dtype_kw() -> str:
    """transformers >= 4.56 renamed ``torch_dtype`` to ``dtype``."""
    try:
        import transformers
        nums = [int(x) for x in re.findall(r"\d+", transformers.__version__)[:2]]
        return "dtype" if tuple(nums) >= (4, 56) else "torch_dtype"
    except Exception:
        return "torch_dtype"


def _cpu_budget_gb() -> float:
    """RAM accelerate may use for offloaded layers: 80% of what is free now (psutil ships with
    accelerate), so offloading never pushes the computer into swapping or the OOM killer."""
    try:
        import psutil
        return max(2.0, psutil.virtual_memory().available / _GB * 0.8)
    except Exception:
        return 48.0


def estimate_params_b(model_id: str, path: str | None) -> float:
    """Parameter count in billions: from the name, else from config.json, else 8."""
    p = gpu.params_from_name(model_id) or (gpu.params_from_name(path) if path else None)
    if p:
        return p
    try:
        cfg = json.loads(open(os.path.join(path or "", "config.json"), encoding="utf-8").read())
        cfg = cfg.get("text_config", cfg)
        h, L = int(cfg["hidden_size"]), int(cfg["num_hidden_layers"])
        inter = int(cfg.get("intermediate_size") or 4 * h)
        vocab = int(cfg.get("vocab_size") or 32000)
        heads = int(cfg.get("num_attention_heads") or 1)
        kv = int(cfg.get("num_key_value_heads") or heads)
        experts = int(cfg.get("num_experts") or cfg.get("num_local_experts") or 1)
        moe_inter = int(cfg.get("moe_intermediate_size") or inter)
        attn = 2 * h * h + 2 * h * (h * kv // max(1, heads))
        mlp = 3 * h * (moe_inter * experts if experts > 1 else inter)
        emb = vocab * h * (1 if cfg.get("tie_word_embeddings") else 2)
        return (L * (attn + mlp) + emb) / 1e9
    except Exception:
        return 8.0


class TransformersTranslator(LLMTranslator):
    needs_subprocess = True
    backend_id = "transformers"

    def __init__(self, cfg, reporter=None) -> None:
        super().__init__(cfg, reporter)
        self.model_id = (cfg.model or catalog.engine("transformers")["default_model"]).strip()
        self.model = None
        self.tok = None
        self.device = "cpu"
        self._input_device = "cpu"

    # ------------------------------------------------------------------ loading
    def load(self) -> None:
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: F401
        except ImportError as e:
            raise TranslatorFatalError(
                "The local-model engine needs PyTorch and transformers (the 'full' install). "
                f"Missing: {e.name}. Re-run the setup script with the full option, or choose Ollama.") from e
        from ..core.hub import ensure_model
        path = ensure_model(self.model_id, self.reporter, required=["config.json"], label=self.model_id,
                            auto_weights=True)
        mps = getattr(torch.backends, "mps", None)
        if torch.cuda.is_available():
            self.device = "cuda"
        elif mps is not None and mps.is_available():
            self.device = "mps"
        else:
            self.device = "cpu"
        self.tok = AutoTokenizer.from_pretrained(path)
        if self.tok.pad_token_id is None and self.tok.eos_token_id is not None:
            self.tok.pad_token = self.tok.eos_token
        if self.device == "cuda":
            self._load_cuda(path)
        else:
            self._load_other(path)
        self.model.eval()
        self.log(f"Loaded {self.model_id} on {self.device}.")

    def _load_other(self, path: str) -> None:
        import torch
        from transformers import AutoModelForCausalLM
        if (self.cfg.quantization or "none") != "none":
            self.log("4-/8-bit quantisation needs an NVIDIA GPU (bitsandbytes); loading "
                     + ("in float16 on the Apple GPU." if self.device == "mps" else "in float32 on the CPU "
                        "(very slow - Ollama is recommended without an NVIDIA GPU)."), "warning")
        dtype = torch.float16 if self.device == "mps" else torch.float32
        model = AutoModelForCausalLM.from_pretrained(path, **{_dtype_kw(): dtype})
        self.model = model.to(self.device)
        self._input_device = self.device

    def _load_cuda(self, path: str) -> None:
        import torch
        from transformers import AutoModelForCausalLM
        quant = (self.cfg.quantization or "4bit").lower()
        if quant in ("4bit", "8bit") and importlib.util.find_spec("bitsandbytes") is None:
            self.log("bitsandbytes is not installed; loading in 16-bit (needs much more VRAM).", "warning")
            quant = "none"
        if importlib.util.find_spec("accelerate") is None:
            raise TranslatorFatalError("The 'accelerate' package is required: pip install accelerate")
        cdtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        params = estimate_params_b(self.model_id, path)
        factor = {"4bit": 0.6, "8bit": 1.1}.get(quant, 2.0)
        need = params * factor + 1.5
        free = gpu.free_vram_gb() or 0.0
        self.log(f"VRAM free: {free:.1f} GB; {self.model_id} ({quant}) needs about {need:.1f} GB.")

        def qconfig(offload: bool):
            if quant == "none":
                return None
            from transformers import BitsAndBytesConfig
            if quant == "8bit":
                return BitsAndBytesConfig(load_in_8bit=True, llm_int8_enable_fp32_cpu_offload=offload)
            return BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                      bnb_4bit_compute_dtype=cdtype, bnb_4bit_use_double_quant=True,
                                      llm_int8_enable_fp32_cpu_offload=offload)

        def attempt(offload: bool):
            kw: dict = {_dtype_kw(): cdtype}
            qc = qconfig(offload)
            if qc is not None:
                kw["quantization_config"] = qc
            if offload:
                gpu_gb = max(1.0, (gpu.free_vram_gb() or free) - 1.5)
                kw["device_map"] = "auto"
                kw["max_memory"] = {0: f"{gpu_gb:.1f}GiB", "cpu": f"{_cpu_budget_gb():.0f}GiB"}
            else:
                kw["device_map"] = {"": 0}
            return AutoModelForCausalLM.from_pretrained(path, **kw)

        offload_first = free > 0 and free < need
        if offload_first:
            self.log(f"Not enough free VRAM for {self.model_id}; part of it will run on the CPU. This is "
                     "SLOW. Close other GPU programs or choose a smaller model (e.g. Qwen3-4B) or Ollama.",
                     "warning")
        oom = False
        if not offload_first:
            try:
                self.model = attempt(False)
            except Exception as e:  # noqa: BLE001
                if not gpu.is_oom_error(e):
                    raise
                oom = True
            if oom:
                gpu.release_memory()
                self.log("Out of GPU memory while loading; retrying with part of the model on the CPU "
                         "(slow).", "warning")
        if self.model is None:
            self.model = attempt(True)
        self._input_device = "cuda:0"

    def unload(self) -> None:
        self.model = None
        self.tok = None
        gpu.release_memory()

    def after_batch(self) -> None:
        gpu.release_memory()

    # ------------------------------------------------------------------ generation
    def _template(self, system: str, user: str) -> str:
        tok = self.tok
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for m in (msgs, [{"role": "user", "content": system + "\n\n" + user}]):
            try:
                return tok.apply_chat_template(m, tokenize=False, add_generation_prompt=True,
                                               enable_thinking=False)
            except TypeError:
                try:
                    return tok.apply_chat_template(m, tokenize=False, add_generation_prompt=True)
                except Exception:   # e.g. "System role not supported": merge into the user turn
                    continue
            except Exception:
                continue
        return f"{system}\n\n{user}\n\n"

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        import torch
        if self.model is None or self.tok is None:
            raise TranslatorFatalError("Model is not loaded")
        prompt = self._template(system, user)
        enc = self.tok(prompt, return_tensors="pt", add_special_tokens=False)
        # Some tokenizers also return token_type_ids; causal-LM generate() rejects them
        # ("model_kwargs are not used by the model").
        enc = {k: v.to(self._input_device) for k, v in enc.items() if k in ("input_ids", "attention_mask")}
        n_in = int(enc["input_ids"].shape[1])
        user_tokens = len(self.tok(user, add_special_tokens=False)["input_ids"])
        max_new = int(max(64, min(max_tokens, user_tokens * 2 + 96)))
        gen = {"max_new_tokens": max_new,
               "pad_token_id": self.tok.pad_token_id if self.tok.pad_token_id is not None
               else self.tok.eos_token_id}
        t = float(self.cfg.temperature)
        if t <= 0.15:
            gen.update(do_sample=False, temperature=None, top_p=None, top_k=None)
        else:
            gen.update(do_sample=True, temperature=t, top_p=0.9)
        with torch.inference_mode():
            out = self.model.generate(**enc, **gen)
        text = self.tok.decode(out[0][n_in:], skip_special_tokens=True)
        del out, enc
        return text
