"""Translator interface shared by every translation backend."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from ..config import TranslationConfig
from ..models import Chunk, TranslationItem
from ..progress import CancelToken, NullReporter, Reporter

if TYPE_CHECKING:  # pragma: no cover
    from .cache import TranslationCache


class TranslatorFatalError(RuntimeError):
    """A systemic problem (server not running, bad API key, model missing...): stop the stage.

    Per-sentence problems never raise this; they go through the fallbacks instead.
    """


class Translator(ABC):
    needs_subprocess: bool = False     # True for local GPU backends (transformers, nllb)
    backend_id: str = ""

    def __init__(self, cfg: TranslationConfig, reporter: Reporter | None = None) -> None:
        self.cfg = cfg
        self.reporter: Reporter = reporter or NullReporter()
        self.cancel_token: CancelToken | None = None   # set by translate(); used by network calls

    def load(self) -> None:  # noqa: B027 - optional hook
        """Load the model / check the server. Called once before translating."""

    def unload(self) -> None:  # noqa: B027 - optional hook
        """Free the model. Always called (in a finally) after translating."""

    @abstractmethod
    def translate(self, items: list[TranslationItem], source_lang: str, target_lang: str,
                  cancel: CancelToken | None = None,
                  cache: "TranslationCache | None" = None) -> dict[int, list[str]]:
        """Return {sentence_id: [text per chunk]}; each list has len(item.chunks) entries.

        ``cache`` (optional) is consulted first and written after every batch.
        """

    # ------------------------------------------------------------------ helpers
    @property
    def model_name(self) -> str:
        return self.cfg.model or ""

    def log(self, message: str, level: str = "info") -> None:
        self.reporter.log(message, level)

    # ------------------------------------------------------------------ cancellable I/O
    def post_cancellable(self, session, url: str, **kwargs):
        """``session.post(url, **kwargs)`` that returns early when the job is cancelled.

        A blocking HTTP request can take minutes (slow local model, long API queue). The
        request runs in a daemon thread and we poll the cancel token, so pressing Cancel
        stops the job within ~0.25 s instead of waiting for the request timeout. The
        abandoned request finishes (or times out) quietly in the background.
        """
        import threading

        token = self.cancel_token
        if token is None:
            return session.post(url, **kwargs)
        box: dict = {}

        def _run() -> None:
            try:
                box["r"] = session.post(url, **kwargs)
            except BaseException as e:  # noqa: BLE001 - re-raised in the caller's thread
                box["e"] = e

        t = threading.Thread(target=_run, name="lisan-http", daemon=True)
        t.start()
        while t.is_alive():
            t.join(0.25)
            token.raise_if_cancelled()
        if "e" in box:
            raise box["e"]
        return box["r"]

    def sleep_cancellable(self, seconds: float) -> None:
        """time.sleep that wakes up immediately on cancel (used for retry back-off)."""
        import time

        end = time.monotonic() + max(0.0, seconds)
        while True:
            if self.cancel_token is not None:
                self.cancel_token.raise_if_cancelled()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.25, left))


def pseudo_chunks(chunks: list[str]) -> list[Chunk]:
    """Chunk objects for align.split_translation when only the chunk texts are known.

    Times are proportional to text length so any length- or duration-based split agrees.
    """
    out: list[Chunk] = []
    pos, word = 0.0, 0
    for c in chunks:
        n_words = max(1, len(c.split()))
        length = max(1, len(c))
        out.append(Chunk(start=pos / 15.0, end=(pos + length) / 15.0, text=c,
                         word_start=word, word_end=word + n_words))
        pos += length + 1
        word += n_words
    return out


def split_into_chunks(text: str, chunks: list[str], target_lang: str) -> list[str]:
    """Split a whole translated sentence into len(chunks) pieces (core.align)."""
    n = len(chunks)
    text = " ".join((text or "").split())
    if n <= 1:
        return [text]
    try:
        from ..core.align import split_translation
        pieces = list(split_translation(text, pseudo_chunks(chunks), target_lang))
    except ImportError:
        pieces = _proportional_split(text, chunks)
    if len(pieces) != n:
        pieces = (pieces + [""] * n)[:n] if len(pieces) < n else pieces[:n - 1] + [" ".join(pieces[n - 1:])]
    return [p.strip() for p in pieces]


def _proportional_split(text: str, chunks: list[str]) -> list[str]:
    """Minimal fallback used only if core.align is unavailable."""
    toks = text.split()
    n = len(chunks)
    if not toks:
        return [""] * n
    weights = [max(1, len(c)) for c in chunks]
    total = sum(weights)
    out, start, acc = [], 0, 0
    for i, w in enumerate(weights):
        acc += w
        end = len(toks) if i == n - 1 else max(start, round(len(toks) * acc / total))
        out.append(" ".join(toks[start:end]))
        start = end
    return out
