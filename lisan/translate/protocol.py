"""Shared LLM translation protocol: batching, JSON prompting, robust parsing, validation,
retries and fallbacks. Backends only implement ``complete(system, user, max_tokens) -> str``.

Per batch:
  1. one JSON request with up to ``cfg.batch_size`` sentences (+ context and look-ahead)
  2. validate every item (segment count, nothing empty, right script, actually translated)
  3. optional refine pass (proofreading) for the items that passed
  4. fallback 1: failed items are retried alone (up to ``cfg.max_retries`` times)
  5. fallback 2: plain-text translation of the whole sentence + core.align.split_translation
  6. worst case: keep the source text and log a warning (never crash on one sentence)
On out-of-memory the batch size halves (``shrink_batch``) and the batch is retried.
"""
from __future__ import annotations

import json
import re
import unicodedata
from abc import abstractmethod
from collections import Counter
from typing import Any

from .. import languages
from ..core import gpu
from ..models import TranslationItem
from ..progress import CancelToken, Cancelled
from . import prompts
from .base import Translator, TranslatorFatalError, split_into_chunks
from .cache import TranslationCache, make_key

# ----------------------------------------------------------------------------- scripts
_RANGES: list[tuple[int, int, str]] = [
    (0x0041, 0x024F, "Latn"), (0x1E00, 0x1EFF, "Latn"), (0xFF21, 0xFF5A, "Latn"),
    (0x0370, 0x03FF, "Grek"), (0x1F00, 0x1FFF, "Grek"),
    (0x0400, 0x052F, "Cyrl"), (0x0530, 0x058F, "Armn"), (0x0590, 0x05FF, "Hebr"),
    (0x0600, 0x06FF, "Arab"), (0x0750, 0x077F, "Arab"), (0x08A0, 0x08FF, "Arab"),
    (0xFB50, 0xFDFF, "Arab"), (0xFE70, 0xFEFF, "Arab"), (0xFB1D, 0xFB4F, "Hebr"),
    (0x0900, 0x097F, "Deva"), (0x0980, 0x09FF, "Beng"), (0x0A00, 0x0A7F, "Guru"),
    (0x0A80, 0x0AFF, "Gujr"), (0x0B00, 0x0B7F, "Orya"), (0x0B80, 0x0BFF, "Taml"),
    (0x0C00, 0x0C7F, "Telu"), (0x0C80, 0x0CFF, "Knda"), (0x0D00, 0x0D7F, "Mlym"),
    (0x0D80, 0x0DFF, "Sinh"), (0x0E00, 0x0E7F, "Thai"), (0x0E80, 0x0EFF, "Laoo"),
    (0x1000, 0x109F, "Mymr"), (0x10A0, 0x10FF, "Geor"), (0x1100, 0x11FF, "Hang"),
    (0x1200, 0x139F, "Ethi"), (0x1780, 0x17FF, "Khmr"),
    (0x3040, 0x30FF, "Kana"), (0x31F0, 0x31FF, "Kana"), (0xFF66, 0xFF9F, "Kana"),
    (0x3400, 0x4DBF, "Hani"), (0x4E00, 0x9FFF, "Hani"), (0xF900, 0xFAFF, "Hani"),
    (0x20000, 0x2FA1F, "Hani"), (0x3130, 0x318F, "Hang"), (0xAC00, 0xD7AF, "Hang"),
]
_SCRIPT_NAMES = {"Latn": "Latin", "Grek": "Greek", "Cyrl": "Cyrillic", "Arab": "Arabic", "Hebr": "Hebrew",
                 "Hani": "Chinese", "Kana": "Japanese kana", "Hang": "Korean", "Thai": "Thai",
                 "Deva": "Devanagari"}

_ARABIC_SCRIPT = {"ar", "fa", "ur", "ps", "sd"}
_CYRILLIC = {"ru", "uk", "bg", "mk", "be", "kk", "tg", "mn"}
_LANG_SCRIPTS: dict[str, set[str]] = {
    **{c: {"Arab"} for c in _ARABIC_SCRIPT}, **{c: {"Cyrl"} for c in _CYRILLIC},
    "sr": {"Cyrl", "Latn"}, "he": {"Hebr"}, "el": {"Grek"},
    "zh": {"Hani"}, "zh-TW": {"Hani"}, "yue": {"Hani"}, "ja": {"Hani", "Kana"}, "ko": {"Hang"},
    "th": {"Thai"}, "lo": {"Laoo"}, "km": {"Khmr"}, "my": {"Mymr"},
    "hi": {"Deva"}, "mr": {"Deva"}, "ne": {"Deva"}, "bn": {"Beng"}, "pa": {"Guru"}, "ta": {"Taml"},
    "te": {"Telu"}, "gu": {"Gujr"}, "kn": {"Knda"}, "ml": {"Mlym"}, "si": {"Sinh"}, "hy": {"Armn"},
    "ka": {"Geor"}, "am": {"Ethi"},
}


def script_of(ch: str) -> str | None:
    cp = ord(ch)
    for lo, hi, name in _RANGES:
        if lo <= cp <= hi:
            return name
    return None


def target_scripts(lang: str) -> set[str]:
    return _LANG_SCRIPTS.get(languages.get(lang).code, {"Latn"})


def script_counts(text: str) -> Counter:
    c: Counter = Counter()
    for ch in text:
        if ch.isalpha():
            s = script_of(ch)
            if s:
                c[s] += 1
    return c


_URLISH = re.compile(r"(https?://|www\.|\S+@\S+\.\w+|\.(com|org|net|io)\b)", re.I)


def is_passthrough(src: str) -> bool:
    """True if a source segment is a name, number or URL (fine to keep in Latin letters)."""
    s = src.strip()
    if not s:
        return True
    if _URLISH.search(s):
        return True
    letters = [ch for ch in s if ch.isalpha()]
    if not letters:
        return True   # numbers / punctuation only
    words = [w.strip(".,;:!?\"'()[]-") for w in s.split()]
    words = [w for w in words if w]
    if 0 < len(words) <= 4 and all(w[:1].isupper() or w[:1].isdigit() for w in words):
        return True
    return False


_LATIN_RUN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+")


def _new_latin_letters(src: str, out: str) -> int:
    """Latin letters in ``out``, not counting names, acronyms and brands copied from the source
    ("FBI", "Michael Jordan", "iPhone"): keeping those in Latin letters inside Arabic, Chinese...
    is legitimate. Lower-case source words that leak into the output still count."""
    src_words = {w.lower() for w in _LATIN_RUN.findall(src or "")}
    n = 0
    for run in _LATIN_RUN.findall(out or ""):
        if any(ch.isupper() for ch in run) and run.lower() in src_words:
            continue
        n += len(run)
    return n


def script_problem(src: str, out: str, target_lang: str) -> str | None:
    counts = script_counts(out)
    if not counts:
        return None
    allowed = target_scripts(target_lang)
    src_scripts = set(script_counts(src))
    foreign = {s for s in counts if s not in allowed and s != "Latn" and s not in src_scripts}
    if foreign:
        names = ", ".join(sorted(_SCRIPT_NAMES.get(s, s) for s in foreign))
        return f"contains {names} characters"
    if "Latn" not in allowed:
        latin = _new_latin_letters(src, out)
        native = sum(counts.get(s, 0) for s in allowed)
        if latin > native and not is_passthrough(src):
            return f"is mostly Latin letters instead of {languages.name(target_lang)} script"
    return None


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", s.lower()).split())


def validate_segments(src: list[str], out: list[str] | None, target_lang: str,
                      source_lang: str = "") -> str | None:
    """Return None if ``out`` is a valid translation of ``src``, else a short reason."""
    if out is None:
        return "item missing from the answer"
    if len(out) != len(src):
        return f"returned {len(out)} segments instead of {len(src)}"
    for i, (s, o) in enumerate(zip(src, out, strict=False), 1):
        if not o.strip():
            return f"segment {i} is empty"
        p = script_problem(s, o, target_lang)
        if p:
            return f"segment {i} {p}"
        if len(o) > 5 * len(s) + 60:
            return f"segment {i} is far longer than its source (added text?)"
    src_text, out_text = " ".join(src), " ".join(out)
    same_lang = source_lang and languages.get(source_lang).code == languages.get(target_lang).code
    if not same_lang and _norm(src_text) == _norm(out_text) and len(src_text.split()) >= 4:
        return "was not translated (output equals the source)"
    return None


# ----------------------------------------------------------------------------- clean-up
_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
TASHKEEL = re.compile(r"[ً-ْٰـ]")
EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_BIDI = re.compile(r"[‎‏‪-‮⁦-⁩]")
_QUOTE_PAIRS = [('"', '"'), ("“", "”"), ("«", "»"), ("'", "'"), ("„", "“"), ("‘", "’"), ("「", "」")]


def strip_reasoning(raw: str) -> str:
    s = _THINK_RE.sub("", raw or "")
    low = s.lower()
    if "</think>" in low:                       # opening tag was in the prompt template
        s = s[low.rfind("</think>") + len("</think>"):]
    if "<think>" in s.lower():                  # unterminated thinking: nothing usable after it
        s = s[:s.lower().find("<think>")]
    return s.strip()


def _label_re(target_lang: str) -> re.Pattern:
    L = languages.get(target_lang)
    labels = {"translation", "translated", "output", "answer", "subtitle", "[translate]",
              L.name.lower(), L.code.lower(), L.native.lower()}
    alt = "|".join(re.escape(x) for x in sorted(labels, key=len, reverse=True) if x)
    return re.compile(rf"^\s*(?:\[translate\]\s*|(?:{alt})\s*[:：]\s*)", re.I)


def clean_segment(text: Any, target_lang: str, src: str = "") -> str:
    t = strip_reasoning(str(text if text is not None else ""))
    t = _label_re(target_lang).sub("", t)
    t = _BIDI.sub("", t)
    t = " ".join(t.split())
    s = src.strip()
    for a, b in _QUOTE_PAIRS:
        if len(t) >= 2 and t.startswith(a) and t.endswith(b) and not (s.startswith(a) or s.startswith('"')):
            inner = t[len(a):-len(b)]
            if a not in inner and b not in inner:
                t = inner.strip()
            break
    if languages.get(target_lang).code in _ARABIC_SCRIPT:
        t = TASHKEEL.sub("", t).translate(EASTERN_DIGITS)
    return unicodedata.normalize("NFC", t).strip()


# ----------------------------------------------------------------------------- parsing
def _first_json_span(s: str) -> str | None:
    starts = [i for i in (s.find("{"), s.find("[")) if i >= 0]
    if not starts:
        return None
    i0 = min(starts)
    stack, in_str, esc = [], False, False
    for i in range(i0, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack[-1] != ch:
                return None
            stack.pop()
            if not stack:
                return s[i0:i + 1]
    return None


def _loads_lenient(span: str) -> Any:
    try:
        return json.loads(span)
    except ValueError:
        pass
    fixed = re.sub(r",\s*([}\]])", r"\1", span)
    try:
        return json.loads(fixed)
    except ValueError:
        return None


def extract_json(raw: str) -> Any:
    """Strip <think> blocks and ``` fences, then parse the first JSON object (trailing commas ok)."""
    s = strip_reasoning(raw)
    for m in re.finditer(r"```[a-zA-Z0-9_-]*\s*(.*?)```", s, re.S):
        span = _first_json_span(m.group(1))
        if span:
            obj = _loads_lenient(span)
            if obj is not None:
                return obj
    s = re.sub(r"```[a-zA-Z0-9_-]*", "", s)
    span = _first_json_span(s)
    return _loads_lenient(span) if span else None


def parse_response(raw: str, expected_ids: list[int]) -> dict[int, list[str]]:
    """{local_id: [segments]} from a model answer; tolerant of several shapes."""
    obj = extract_json(raw)
    if obj is None:
        return {}
    items: Any = None
    if isinstance(obj, dict):
        for k in ("items", "translations", "results", "output"):
            if isinstance(obj.get(k), list):
                items = obj[k]
                break
        if items is None and ("segments" in obj or "translation" in obj):
            items = [obj]
        if items is None and obj and all(str(k).strip().isdigit() for k in obj):
            items = [{"id": k, "segments": v} for k, v in obj.items()]
    elif isinstance(obj, list):
        items = obj if all(isinstance(x, dict) for x in obj) else [{"segments": obj}]
    if not isinstance(items, list):
        return {}
    parsed: list[tuple[int, int | None, list[str]]] = []      # (position, id, segments)
    for n, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        segs = it.get("segments", it.get("translation", it.get("text")))
        if isinstance(segs, str):
            segs = [segs]
        if not isinstance(segs, list):
            continue
        segs = ["" if x is None else (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))
                for x in segs]
        rid = it.get("id")
        try:
            rid = int(str(rid).strip()) if rid is not None else None
        except ValueError:
            rid = None
        parsed.append((n, rid, segs))
    ids = [rid for _n, rid, _s in parsed]
    # When the answer has one item per request item but its ids do not match the request
    # exactly (0-based, renumbered, duplicated...), trust the ORDER for every item. Mixing ids
    # and positions would give one sentence the translation of its neighbour.
    positional = (len(items) == len(expected_ids) and len(parsed) == len(items)
                  and sorted(i for i in ids if i is not None) != sorted(expected_ids))
    out: dict[int, list[str]] = {}
    for n, rid, segs in parsed:
        if positional:
            rid = expected_ids[n]
        elif rid is None or rid not in expected_ids:
            if len(items) == len(expected_ids):
                rid = expected_ids[n]          # positional fallback
            elif len(expected_ids) == 1:
                rid = expected_ids[0]
            else:
                continue
        out.setdefault(rid, segs)
    return out


def parse_plain(raw: str, target_lang: str, src: str) -> str:
    s = strip_reasoning(raw)
    if s.lstrip().startswith(("{", "[", "```")):
        obj = extract_json(s)
        if isinstance(obj, dict):
            for k in ("translation", "text", "output"):
                if isinstance(obj.get(k), str):
                    s = obj[k]
                    break
            else:
                segs = parse_response(s, [1]).get(1)
                if segs:
                    s = " ".join(segs)
    lines = [ln for ln in s.splitlines() if ln.strip()]
    s = " ".join(lines)
    return clean_segment(s, target_lang, src)


# ----------------------------------------------------------------------------- protocol
class _ShrinkAndRetry(Exception):
    pass


class LLMTranslator(Translator):
    """Base class for chat-LLM backends. Subclasses implement ``complete``.

    ``expect_json`` is set before every ``complete`` call: True for JSON-protocol requests,
    False for plain-text fallback requests (backends may enable a JSON output mode).
    """

    expect_json: bool = True
    max_consecutive_failures: int = 5
    lookahead_sentences: int = 2

    def __init__(self, cfg, reporter=None) -> None:
        super().__init__(cfg, reporter)
        self._batch_size = max(1, int(cfg.batch_size or 8))
        self._failures = 0

    @abstractmethod
    def complete(self, system: str, user: str, max_tokens: int) -> str:
        """Send one chat request; return the raw assistant text."""

    # ------------------------------------------------------------------ hooks
    @property
    def batch_size(self) -> int:
        return self._batch_size

    def shrink_batch(self) -> bool:
        """Halve the batch size (after OOM). Returns False if it is already 1."""
        if self._batch_size <= 1:
            return False
        self._batch_size = max(1, self._batch_size // 2)
        self.log(f"Out of memory: reducing the batch to {self._batch_size} sentence(s) per request.",
                 "warning")
        return True

    def is_oom(self, exc: BaseException) -> bool:
        return gpu.is_oom_error(exc)

    def on_oom(self) -> None:
        gpu.release_memory()

    def after_batch(self) -> None:
        """Called after every batch (local backends free cached GPU memory here)."""

    def estimate_max_tokens(self, items: list[list[str]], json_mode: bool = True) -> int:
        chars = sum(len(c) for segs in items for c in segs)
        overhead = (40 * len(items) + 60) if json_mode else 40
        return int(min(4096, max(128, 1.6 * chars + overhead + 64)))

    # ------------------------------------------------------------------ request wrapper
    def _call(self, system: str, user: str, max_tokens: int, json_mode: bool = True) -> str:
        self.expect_json = json_mode
        try:
            out = self.complete(system, user, max_tokens)
        except (TranslatorFatalError, Cancelled):
            raise
        except Exception as e:
            if self.is_oom(e):
                raise
            self._failures += 1
            if self._failures >= self.max_consecutive_failures:
                raise TranslatorFatalError(f"Translation requests keep failing ({self._failures} in a "
                                           f"row). Last error: {e}") from e
            raise
        self._failures = 0
        return out or ""

    def _try_call(self, system: str, user: str, max_tokens: int,
                  json_mode: bool = True) -> tuple[str | None, str]:
        """Like _call, but per-request errors return (None, reason). Fatal errors still raise."""
        oom, err = False, ""
        try:
            return self._call(system, user, max_tokens, json_mode), ""
        except (TranslatorFatalError, Cancelled):
            raise
        except Exception as e:
            oom = self.is_oom(e)
            err = "out of memory" if oom else f"{type(e).__name__}: {str(e)[:120]}"
        if oom:
            self.on_oom()
        return None, err

    # ------------------------------------------------------------------ main loop
    def translate(self, items: list[TranslationItem], source_lang: str, target_lang: str,
                  cancel: CancelToken | None = None,
                  cache: TranslationCache | None = None) -> dict[int, list[str]]:
        self.cancel_token = cancel
        order = [it for it in items]
        results: dict[int, list[str]] = {}
        keys: dict[int, str] = {}
        for it in order:
            if not it.chunks:
                results[it.sentence_id] = []
        if cache is not None:
            for it in order:
                if it.sentence_id in results:
                    continue
                k = make_key(self.cfg, target_lang, it.chunks, source_lang)
                keys[it.sentence_id] = k
                hit = cache.get(k)
                if hit is not None and len(hit) == len(it.chunks):
                    results[it.sentence_id] = hit
        pending = [it for it in order if it.sentence_id not in results]
        total = len(order)
        cached = total - len(pending)
        if cached and pending:
            self.log(f"Resuming: {cached} of {total} sentences already translated.")
        elif cached and not pending:
            self.log(f"All {total} sentences already translated (cache).")
        index = {it.sentence_id: i for i, it in enumerate(order)}
        system = prompts.build_system_prompt(source_lang, target_lang, self.cfg)
        self.reporter.progress(cached / total if total else 1.0, f"{cached}/{total} sentences")

        p = 0
        while p < len(pending):
            if cancel is not None:
                cancel.raise_if_cancelled()
            batch = pending[p:p + self._batch_size]
            try:
                new, good_ids = self._translate_batch(batch, order, index, results, source_lang,
                                                      target_lang, system, cancel)
            except _ShrinkAndRetry:
                continue
            results.update(new)
            if cache is not None:
                for sid in good_ids:
                    k = keys.get(sid) or make_key(self.cfg, target_lang,
                                                  order[index[sid]].chunks, source_lang)
                    cache.put(k, new[sid])
                cache.save()
            p += len(batch)
            self.after_batch()
            done = cached + p
            self.reporter.progress(done / total if total else 1.0, f"{done}/{total} sentences")
        return {it.sentence_id: results.get(it.sentence_id, list(it.chunks)) for it in order}

    # ------------------------------------------------------------------ helpers
    def _context(self, order: list[TranslationItem], before: int,
                 results: dict[int, list[str]]) -> list[tuple[str, str]]:
        n = max(0, int(self.cfg.context_sentences))
        ctx: list[tuple[str, str]] = []
        i = before - 1
        while i >= 0 and len(ctx) < n:
            it = order[i]
            tr = results.get(it.sentence_id)
            if tr:
                ctx.append((it.text, " ".join(t for t in tr if t)))
            i -= 1
        ctx.reverse()
        return ctx

    def _lookahead(self, order: list[TranslationItem], after: int) -> list[str]:
        return [it.text for it in order[after + 1:after + 1 + self.lookahead_sentences] if it.text]

    def _check(self, it: TranslationItem, segs: list[str] | None, source_lang: str,
               target_lang: str) -> tuple[list[str] | None, str | None]:
        if segs is None:
            return None, "item missing from the answer"
        cleaned = [clean_segment(s, target_lang, src) for s, src in
                   zip(segs, it.chunks + [""] * max(0, len(segs) - len(it.chunks)), strict=False)]
        reason = validate_segments(it.chunks, cleaned, target_lang, source_lang)
        return (cleaned if reason is None else None), reason

    def _translate_batch(self, batch, order, index, results, source_lang, target_lang, system, cancel):
        local = list(range(1, len(batch) + 1))
        first, last = index[batch[0].sentence_id], index[batch[-1].sentence_id]
        user = prompts.build_user_message([(i, it.chunks) for i, it in zip(local, batch, strict=False)],
                                          self._context(order, first, results),
                                          self._lookahead(order, last), target_lang)
        raw = ""
        oom = False
        try:
            raw = self._call(system, user, self.estimate_max_tokens([it.chunks for it in batch]))
        except (TranslatorFatalError, Cancelled):
            raise
        except Exception as e:
            oom = self.is_oom(e)
            if not oom:
                self.log(f"Translation request failed ({type(e).__name__}: {str(e)[:200]}); "
                         "retrying sentences one by one.", "warning")
        if oom:   # outside the except block, so the traceback no longer pins GPU tensors
            self.on_oom()
            if len(batch) > 1 and self.shrink_batch():
                raise _ShrinkAndRetry()
            self.log("Out of memory even for a single sentence; trying shorter requests.", "warning")
        parsed = parse_response(raw, local) if raw else {}
        new: dict[int, list[str]] = {}
        good: list[int] = []
        failed: list[tuple[TranslationItem, str]] = []
        for lid, it in zip(local, batch, strict=False):
            cleaned, reason = self._check(it, parsed.get(lid), source_lang, target_lang)
            if cleaned is not None:
                new[it.sentence_id] = cleaned
                good.append(it.sentence_id)
            else:
                failed.append((it, reason or "invalid"))

        if self.cfg.refine and good:
            self._refine([it for it in batch if it.sentence_id in new], new, source_lang, target_lang)

        merged = dict(results)
        merged.update(new)
        for it, reason in failed:
            if cancel is not None:
                cancel.raise_if_cancelled()
            pos = index[it.sentence_id]
            texts = self._fallback_single(it, reason, order, pos, merged, source_lang, target_lang, system)
            if texts is None:
                texts = self._fallback_plain(it, order, pos, merged, source_lang, target_lang)
            if texts is None:
                self.log(f"Could not translate sentence {it.sentence_id} into "
                         f"{languages.name(target_lang)}; keeping the original text: "
                         f"\"{it.text[:80]}\"", "warning")
                texts = list(it.chunks)
            else:
                good.append(it.sentence_id)
            new[it.sentence_id] = texts
            merged[it.sentence_id] = texts
        return new, good

    def _fallback_single(self, it, reason, order, pos, results, source_lang, target_lang, system):
        tries = max(0, int(self.cfg.max_retries))
        for _attempt in range(tries):
            reminder = (f"Your previous answer was rejected: it {reason}. Return exactly "
                        f"{len(it.chunks)} non-empty segment(s), written in "
                        f"{languages.name(target_lang)}.")
            user = prompts.build_user_message([(1, it.chunks)], self._context(order, pos, results),
                                              self._lookahead(order, pos), target_lang, reminder)
            raw, err = self._try_call(system, user, self.estimate_max_tokens([it.chunks]))
            if raw is None:
                reason = f"failed with an error ({err})"
                continue
            cleaned, why = self._check(it, parse_response(raw, [1]).get(1), source_lang, target_lang)
            if cleaned is not None:
                return cleaned
            reason = why or reason
        return None

    def _fallback_plain(self, it, order, pos, results, source_lang, target_lang):
        system = prompts.build_plain_system(source_lang, target_lang, self.cfg)
        reminder = ""
        for _ in range(2):
            user = prompts.build_plain_user(it.text, self._context(order, pos, results),
                                            self._lookahead(order, pos)[:1], reminder)
            raw, _err = self._try_call(system, user,
                                       self.estimate_max_tokens([it.chunks], json_mode=False), json_mode=False)
            if raw is None:
                continue
            text = parse_plain(raw, target_lang, it.text)
            why = validate_segments([it.text], [text], target_lang, source_lang)
            if why is None:
                return split_into_chunks(text, it.chunks, target_lang)
            reminder = (f"Your previous answer was rejected: it {why.replace('segment 1 ', '')}. "
                        f"Write ONLY the {languages.name(target_lang)} translation.")
        return None

    def _refine(self, batch, new, source_lang, target_lang) -> None:
        local = list(range(1, len(batch) + 1))
        system = prompts.build_refine_system(source_lang, target_lang, self.cfg)
        user = prompts.build_refine_user([(i, it.chunks, new[it.sentence_id]) for i, it in zip(local, batch, strict=False)],
                                         target_lang)
        raw, err = self._try_call(system, user, self.estimate_max_tokens([it.chunks for it in batch]))
        if raw is None:
            self.log(f"Refine pass skipped for this batch ({err}).", "warning")
            return
        parsed = parse_response(raw, local)
        for lid, it in zip(local, batch, strict=False):
            cleaned, _ = self._check(it, parsed.get(lid), source_lang, target_lang)
            if cleaned is not None:
                new[it.sentence_id] = cleaned
