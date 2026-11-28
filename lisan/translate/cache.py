"""Per-language translation cache: one JSON file per target language in the job's work dir.

Keys are sha1(backend|model|target|chunks joined with U+241F|glossary|context|instructions), so
editing one sentence only re-translates that sentence, and a crash resumes where it stopped.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

from ..config import TranslationConfig

SEP = "␟"     # SYMBOL FOR UNIT SEPARATOR
CACHE_VERSION = 1


def make_key(cfg: TranslationConfig, target_lang: str, chunks: list[str], source_lang: str = "") -> str:
    instructions = cfg.custom_instructions or ""
    if cfg.refine:
        instructions += "|refine"
    parts = [cfg.backend or "", cfg.model or "", target_lang, SEP.join(c.strip() for c in chunks),
             cfg.glossary or "", cfg.video_context or "", instructions]
    if source_lang:
        parts.append(source_lang)
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def cache_path(cache_dir: str | os.PathLike, lang: str) -> Path:
    return Path(cache_dir) / f"translations.{lang}.json"


class TranslationCache:
    def __init__(self, cache_dir: str | os.PathLike, lang: str, enabled: bool = True) -> None:
        self.lang = lang
        self.enabled = enabled
        self.path = cache_path(cache_dir, lang)
        self._lock = threading.Lock()
        self._data: dict[str, list[str]] = {}
        self._dirty = False
        if enabled:
            self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("entries"), dict):
                self._data = {k: [str(x) for x in v] for k, v in raw["entries"].items()
                              if isinstance(v, list)}
        except (OSError, ValueError):
            self._data = {}

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key: str) -> list[str] | None:
        if not self.enabled:
            return None
        v = self._data.get(key)
        return list(v) if v is not None else None

    def put(self, key: str, texts: list[str]) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._data[key] = [str(t) for t in texts]
            self._dirty = True

    def save(self) -> None:
        """Atomic write (temp file + os.replace)."""
        if not self.enabled or not self._dirty:
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"version": CACHE_VERSION, "lang": self.lang, "entries": self._data},
                                      ensure_ascii=False, indent=0), encoding="utf-8")
            os.replace(tmp, self.path)
            self._dirty = False
