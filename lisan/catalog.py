"""Model and engine catalog shown in the GUI and documented in docs/MODELS.md.

Pure data, no heavy imports. Every model field in the GUI stays *editable*, so users can type
any other model id; these are only suggestions.
"""
from __future__ import annotations

# ------------------------------------------------------------------ transcription (faster-whisper)
WHISPER_MODELS: list[dict] = [
    {"id": "large-v3", "label": "Large v3 - best accuracy (recommended)", "vram_gb": 4.5,
     "speed": "slow", "notes": "Most accurate for all languages."},
    {"id": "large-v3-turbo", "label": "Large v3 Turbo - near-best accuracy, ~4x faster", "vram_gb": 3.0,
     "speed": "fast", "notes": "Great default when speed matters."},
    {"id": "distil-large-v3", "label": "Distil Large v3 - English only, fast", "vram_gb": 2.5,
     "speed": "fast", "notes": "English audio only."},
    {"id": "medium", "label": "Medium - balanced", "vram_gb": 2.5, "speed": "medium", "notes": ""},
    {"id": "small", "label": "Small - light", "vram_gb": 1.5, "speed": "fast", "notes": ""},
    {"id": "base", "label": "Base - very light", "vram_gb": 1.0, "speed": "very fast", "notes": ""},
    {"id": "tiny", "label": "Tiny - fastest, lowest accuracy", "vram_gb": 1.0, "speed": "very fast", "notes": ""},
]

# ------------------------------------------------------------------ translation engines
OPENAI_PRESETS: list[dict] = [
    {"id": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1",
     "models": ["gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini"]},
    {"id": "gemini", "label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
     "models": ["gemini-2.5-flash", "gemini-2.5-pro"]},
    {"id": "openrouter", "label": "OpenRouter (many models)", "base_url": "https://openrouter.ai/api/v1",
     "models": ["qwen/qwen3-235b-a22b", "google/gemini-2.5-flash", "deepseek/deepseek-chat"]},
    {"id": "deepseek", "label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "models": ["deepseek-chat"]},
    {"id": "groq", "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
     "models": ["llama-3.3-70b-versatile"]},
    {"id": "mistral", "label": "Mistral", "base_url": "https://api.mistral.ai/v1", "models": ["mistral-large-latest"]},
    {"id": "lmstudio", "label": "LM Studio (local)", "base_url": "http://localhost:1234/v1", "models": []},
    {"id": "custom", "label": "Custom OpenAI-compatible server", "base_url": "", "models": []},
]

TRANSLATION_ENGINES: list[dict] = [
    {"id": "ollama", "label": "Ollama (local, recommended)",
     "description": "Runs open models on your own GPU through the free Ollama app. "
                    "Manages memory for you. Install from https://ollama.com",
     "default_model": "qwen3:8b", "default_base_url": "http://localhost:11434",
     "models": [
         {"id": "qwen3:8b", "label": "Qwen3 8B - strong multilingual, ~6 GB VRAM"},
         {"id": "qwen3:14b", "label": "Qwen3 14B - better quality, ~10 GB VRAM"},
         {"id": "qwen3:4b", "label": "Qwen3 4B - light, ~3.5 GB VRAM"},
         {"id": "gemma3:12b", "label": "Gemma 3 12B - very good translator, ~9 GB VRAM"},
         {"id": "gemma3:4b", "label": "Gemma 3 4B - light, ~4 GB VRAM"},
         {"id": "aya-expanse:8b", "label": "Aya Expanse 8B - 23 languages incl. Arabic, ~6 GB VRAM"},
     ]},
    {"id": "transformers", "label": "Local model (Hugging Face Transformers)",
     "description": "Loads any Hugging Face chat model directly, 4-bit quantised. "
                    "Needs the 'full' install (PyTorch).",
     "default_model": "Qwen/Qwen3-8B", "default_base_url": "",
     "models": [
         {"id": "Qwen/Qwen3-8B", "label": "Qwen3 8B (4-bit ~6 GB VRAM)"},
         {"id": "Qwen/Qwen3-14B", "label": "Qwen3 14B (4-bit ~10.5 GB VRAM)"},
         {"id": "Qwen/Qwen3-4B", "label": "Qwen3 4B (4-bit ~3.5 GB VRAM)"},
         {"id": "CohereLabs/aya-expanse-8b", "label": "Aya Expanse 8B (gated: accept licence on HF)"},
         {"id": "Qwen/Qwen2.5-7B-Instruct", "label": "Qwen2.5 7B Instruct"},
     ]},
    {"id": "openai", "label": "Cloud API (OpenAI-compatible)",
     "description": "OpenAI, Gemini, OpenRouter, DeepSeek, Groq, Mistral, LM Studio... "
                    "Uses no VRAM. Costs money per use with most providers; audio never leaves "
                    "your PC, only the transcript text is sent.",
     "default_model": "gpt-4.1-mini", "default_base_url": "https://api.openai.com/v1",
     "models": []},
    {"id": "nllb", "label": "NLLB-200 (fast, light, 200 languages)",
     "description": "Meta's dedicated translation model. Fast and light but less natural than an LLM. "
                    "Licence CC-BY-NC 4.0: NON-COMMERCIAL use only.",
     "default_model": "facebook/nllb-200-distilled-600M", "default_base_url": "",
     "models": [
         {"id": "facebook/nllb-200-distilled-600M", "label": "600M distilled (~1.5 GB VRAM)"},
         {"id": "facebook/nllb-200-distilled-1.3B", "label": "1.3B distilled (~3 GB VRAM)"},
         {"id": "facebook/nllb-200-3.3B", "label": "3.3B (~7 GB VRAM)"},
     ]},
    {"id": "none", "label": "No translation (original language only)",
     "description": "Only transcribe; subtitles stay in the spoken language.",
     "default_model": "", "default_base_url": "", "models": []},
]


def engine(engine_id: str) -> dict:
    for e in TRANSLATION_ENGINES:
        if e["id"] == engine_id:
            return e
    return TRANSLATION_ENGINES[0]


VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpg", ".mpeg", ".ts", ".mts"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS
