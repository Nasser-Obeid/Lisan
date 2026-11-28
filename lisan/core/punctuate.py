"""Punctuation restoration and true-casing, aligned back onto Whisper's word timings.

Why
---
Sentence building and cue planning both depend on punctuation. On noisy, fast or overlapping
speech Whisper often returns long lowercase stretches without a single full stop ("what time
when did you uh move in with your mom again oh wow um how long goes that..."). Those stretches
are re-punctuated here *before* sentences are built.

How
---
* ``restore`` runs the multilingual ``punctuators`` ONNX model (47 languages, CPU only, no VRAM).
  The model sees lower-cased words with punctuation stripped (that is the input domain it was
  trained on), in windows of ~200 words with 30 words of context on each side, so the edge of a
  window never invents a sentence end: only the window's *core* is used.
* ``apply_restored_text`` aligns the model's output tokens back onto the original words with
  difflib on normalised forms and copies punctuation and casing. Timings are never touched, and
  a word the model dropped or rewrote keeps its original text.
* ``heuristic_restore`` is the dependency-free fallback (and the path for languages the model
  does not cover, and for Chinese/Japanese/Thai where Whisper's tokens are characters): it adds
  sentence ends at clear pauses inside long unpunctuated runs, never right after a function word.

``restore`` must run inside a worker subprocess (it loads a model); the other functions are pure.
"""
from __future__ import annotations

import difflib
import math
from typing import Optional, Sequence

from .. import languages
from ..config import TranscriptionConfig
from ..models import Word
from ..progress import NullReporter, Reporter
from .segment import (CLOSERS, SENTENCE_FINAL, capitalize_first, core_of, first_letter,
                      has_sentence_final, is_cased, lexicon_for, norm_token, split_affixes,
                      starts_lower)

#: Languages covered by 1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase.
MODEL_LANGUAGES = frozenset(
    "af am ar bg bn de el en es et fa fi fr gu hi hr hu id is it ja kk kn ko ky lt lv mk ml mr "
    "nl or pa pl ps pt ro ru rw so sr sw ta te tr uk zh".split())

MIN_RUN = 25          # unpunctuated words before a stretch is considered broken
CONTEXT_WORDS = 30    # context given to the model on each side of a window (not modified)
WINDOW_WORDS = 200    # core size of one model window
AUTO_MARGIN = 8       # in "auto" mode, words re-punctuated around a run (its neighbourhood)
BATCH = 16            # windows per model call (progress granularity)

#: Sentence-final mark inserted by the heuristic, per script. ``None``: the script does not use
#: one (Thai, Lao), so the heuristic leaves the text alone and relies on pauses later.
_FULL_STOP = {"zh": "。", "zh-TW": "。", "yue": "。", "ja": "。", "hi": "।", "mr": "।", "ne": "।",
              "bn": "।", "pa": "।", "ur": "۔", "my": "။", "km": "។", "am": "።", "hy": "։",
              "th": None, "lo": None}

#: Punctuation the model may produce (copied onto words). Anything else on a model token is noise.
_MODEL_PUNCT = set(".,?!;:…。，、？！；：؟،؛।۔")


# =============================================================================================
# Run detection
# =============================================================================================
def unpunctuated_runs(words: Sequence[Word], min_run: int = MIN_RUN) -> list[tuple[int, int]]:
    """Maximal runs ``[a, b)`` of at least ``min_run`` words none of which ends a sentence."""
    runs: list[tuple[int, int]] = []
    a = 0
    for i, w in enumerate(words):
        if has_sentence_final(w.text):
            if i - a >= min_run:
                runs.append((a, i))
            a = i + 1
    if len(words) - a >= min_run:
        runs.append((a, len(words)))
    return runs


def needs_restoration(words: list[Word], min_run: int = MIN_RUN) -> bool:
    """True if any run of ``min_run`` or more words has no sentence-final punctuation."""
    return bool(unpunctuated_runs(words, min_run))


def _base(lang: str) -> str:
    return (lang or "").split("-")[0].lower()


def model_supports(language: str) -> bool:
    """The model is used only for languages it was trained on and that use spaces.

    For Chinese/Japanese/Thai, Whisper's word tokens are single characters or short pieces; the
    model's own sub-word segmentation would not align back onto them reliably.
    """
    return _base(language) in MODEL_LANGUAGES and not languages.get(language).no_spaces


# =============================================================================================
# Model path
# =============================================================================================
def model_input_token(text: str) -> str:
    """What the model sees for one word: lower-case, outer punctuation stripped, inner kept
    ("That's," -> "that's", "a.m." -> "a.m", "2:30" -> "2:30")."""
    return core_of(text)


def _regions(words: Sequence[Word], mode: str) -> list[tuple[int, int]]:
    """Index ranges to re-punctuate: everything ("always") or broken runs plus a margin ("auto")."""
    n = len(words)
    if n == 0 or mode == "off":
        return []
    if mode == "always":
        return [(0, n)]
    regions: list[tuple[int, int]] = []
    for a, b in unpunctuated_runs(words):
        # The margin lets the model fix the sentence the run starts in (its first words usually
        # follow an already punctuated sentence end, which stays as the model decides).
        a2, b2 = max(0, a - AUTO_MARGIN), min(n, b + 1)
        if regions and a2 <= regions[-1][1]:
            regions[-1] = (regions[-1][0], max(regions[-1][1], b2))
        else:
            regions.append((a2, b2))
    return regions


def _windows(a: int, b: int, core: int = WINDOW_WORDS) -> list[tuple[int, int]]:
    """Split ``[a, b)`` into near-equal cores of at most ``core`` words."""
    length = b - a
    if length <= 0:
        return []
    k = max(1, math.ceil(length / core))
    size = length / k
    edges = [a + round(i * size) for i in range(k)] + [b]
    return [(edges[i], edges[i + 1]) for i in range(k) if edges[i + 1] > edges[i]]


def _flatten_output(result) -> list[str]:
    """Model output for one input -> whitespace tokens. Handles List[str] (sentences) and str."""
    if result is None:
        return []
    if isinstance(result, str):
        return result.split()
    parts: list[str] = []
    for r in result:
        if isinstance(r, str):
            parts.extend(r.split())
        elif isinstance(r, (list, tuple)):
            parts.extend(_flatten_output(r))
    return parts


def restore(words: list[Word], cfg: TranscriptionConfig, language: str,
            reporter: Optional[Reporter] = None) -> list[Word]:
    """Restore punctuation/casing according to ``cfg.punctuation`` (auto | always | off).

    Falls back to ``heuristic_restore`` when the language is not supported, when the
    ``punctuators`` package or model cannot be loaded, or when inference fails. Never raises for
    those reasons (a warning is logged). Timings are never changed.
    """
    reporter = reporter or NullReporter()
    mode = (cfg.punctuation or "auto").lower()
    words = [Word(w.text, w.start, w.end, w.prob) for w in words]
    if mode == "off" or not words:
        return words
    if mode == "auto" and not needs_restoration(words):
        return words
    if not model_supports(language):
        reporter.log(f"Punctuation model does not cover '{language}'; using the pause-based "
                     "heuristic for unpunctuated stretches.", "info")
        return heuristic_restore(words, language)

    regions = _regions(words, mode)
    if not regions:
        return words
    try:
        from punctuators.models import PunctCapSegModelONNX  # heavy, lazy
    except Exception as exc:  # ImportError, or a broken onnxruntime install
        reporter.log(f"Punctuation model unavailable ({exc.__class__.__name__}: {exc}); "
                     "using the pause-based heuristic instead.", "warning")
        return heuristic_restore(words, language)
    try:
        model = PunctCapSegModelONNX.from_pretrained(cfg.punctuation_model)
    except Exception as exc:
        reporter.log(f"Could not load punctuation model '{cfg.punctuation_model}' ({exc}); "
                     "using the pause-based heuristic instead.", "warning")
        return heuristic_restore(words, language)

    # Build every window: (core_a, core_b, ctx_a, ctx_b, [(word_index, token)...])
    n = len(words)
    jobs: list[tuple[int, int, list[int], list[str]]] = []
    for a, b in regions:
        for ca, cb in _windows(a, b):
            xa, xb = max(0, ca - CONTEXT_WORDS), min(n, cb + CONTEXT_WORDS)
            idx, toks = [], []
            for k in range(xa, xb):
                t = model_input_token(words[k].text)
                if t:
                    idx.append(k)
                    toks.append(t)
            if toks:
                jobs.append((ca, cb, idx, toks))
    total_words = sum(b - a for a, b in regions)
    reporter.log(f"Restoring punctuation in {len(regions)} stretch(es), {total_words} words.", "info")

    out = list(words)
    try:
        for bstart in range(0, len(jobs), BATCH):
            batch = jobs[bstart:bstart + BATCH]
            results = model.infer(texts=[" ".join(j[3]) for j in batch], apply_sbd=True)
            if isinstance(results, str) or len(results) != len(batch):
                raise RuntimeError("unexpected output shape from the punctuation model")
            for (ca, cb, idx, _toks), res in zip(batch, results):
                tokens = _flatten_output(res)
                window_words = [words[k] for k in idx]
                fixed = apply_restored_text(window_words, tokens)
                for k, w in zip(idx, fixed):
                    if ca <= k < cb:                  # only the core; context stays as it was
                        out[k] = w
            reporter.progress(min(1.0, (bstart + len(batch)) / max(1, len(jobs))),
                              "Restoring punctuation")
    except Exception as exc:
        reporter.log(f"Punctuation model failed ({exc}); using the pause-based heuristic.", "warning")
        return heuristic_restore(words, language)

    # Safety net: if the model still left a very long stretch without a sentence end, apply
    # the heuristic there (with a higher threshold, so real long sentences are left alone).
    return heuristic_restore(out, language, min_run=2 * MIN_RUN, casing=False)


# =============================================================================================
# Alignment of model output onto words
# =============================================================================================
def _model_punct(token: str) -> str:
    """Trailing punctuation the model produced (only marks it can emit)."""
    _lead, _core, trail = split_affixes(token)
    return "".join(ch for ch in trail if ch in _MODEL_PUNCT)


def _apply_case(orig_core: str, model_core: str) -> str:
    """Casing for a word from the model's version of it.

    * Original all lower-case (Whisper's broken stretches): take the model's casing entirely
      ("fbi" -> "FBI", "harris" -> "Harris", "i" -> "I").
    * Original with internal capitals ("iPhone", "DaVinci", "McDonald"): keep it, the user's
      prompt or Whisper got that right and the model would flatten it.
    * Original Capitalised but the model says lower-case: lower-case it (Whisper capitalised a
      word it wrongly thought started a sentence). ALL-CAPS originals are kept.
    """
    if not model_core or orig_core.lower() != model_core.lower():
        # Different spelling: only transfer the first letter's case.
        if model_core and first_letter(model_core).isupper():
            return capitalize_first(orig_core)
        return orig_core
    if orig_core == orig_core.lower():
        return model_core
    rest = orig_core[1:]
    if rest and rest != rest.lower() and rest != rest.upper():
        return orig_core                                  # mixed case: keep
    if orig_core.isupper() and len(orig_core) > 1:
        return orig_core                                  # acronym: keep
    if starts_lower(model_core):
        return orig_core[0].lower() + orig_core[1:]
    return orig_core


def _with_punct(orig: str, punct: str) -> str:
    """``orig`` with its sentence/clause punctuation replaced by ``punct``.

    Closing quotes/brackets and other trailing marks the model cannot produce ("%", "-", "—")
    are kept; the model never sees them, so it cannot decide about them.
    """
    lead, core, trail = split_affixes(orig)
    if not core:
        return orig
    closers = "".join(ch for ch in trail if ch in CLOSERS)
    keep = "".join(ch for ch in trail if ch not in CLOSERS and ch not in _MODEL_PUNCT and ch != ".")
    return lead + core + keep + punct + closers


def _restyle(orig: str, model_tok: str) -> str:
    """Original word with the model's trailing punctuation and casing."""
    lead, core, trail = split_affixes(orig)
    if not core:
        return orig
    mcore = split_affixes(model_tok)[1]
    return _with_punct(lead + _apply_case(core, mcore) + trail, _model_punct(model_tok))


def apply_restored_text(words: list[Word], restored_tokens: list[str]) -> list[Word]:
    """Copy punctuation and casing from model tokens onto ``words``; timings never change.

    The two token streams are aligned with difflib on normalised forms (lower-case, punctuation
    removed). Equal blocks map one-to-one. A replaced block of the same length also maps
    one-to-one (small spelling differences such as digits). A block whose letters are identical
    but split differently ("gon na" vs "gonna", "a.m" vs "a. m.") gets the casing of the model's
    first token on its first word and the punctuation of the model's last token on its last
    word. Every other original word is kept exactly as it was.
    """
    out = [Word(w.text, w.start, w.end, w.prob) for w in words]
    if not words or not restored_tokens:
        return out
    a = [norm_token(w.text) for w in words]
    b = [norm_token(t) for t in restored_tokens]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for d in range(i2 - i1):
                if a[i1 + d] and b[j1 + d]:
                    out[i1 + d].text = _restyle(words[i1 + d].text, restored_tokens[j1 + d])
        elif tag == "replace" and "".join(a[i1:i2]) == "".join(b[j1:j2]):
            model_joined = "".join(restored_tokens[j1:j2])
            if i2 - i1 == 1:
                out[i1].text = _restyle(words[i1].text, model_joined)
                continue
            lead, core, trail = split_affixes(words[i1].text)
            if first_letter(model_joined).isupper():
                core = capitalize_first(core)
            out[i1].text = lead + core + trail
            out[i2 - 1].text = _with_punct(words[i2 - 1].text, _model_punct(restored_tokens[j2 - 1]))
    return out


# =============================================================================================
# Heuristic fallback
# =============================================================================================
HEURISTIC_PAUSE = 0.7      # a pause this long inside a long run is treated as a sentence end
SECOND_PASS_PAUSE = 0.4    # weaker evidence, used only for runs still far too long
SECOND_PASS_RUN = 40


def _english_truecase(token: str) -> str:
    """Fix Whisper's lowercase "i", "i'm"... and "a.m"/"p.m" without the final dot."""
    lead, core, trail = split_affixes(token)
    low = core.lower()
    if low in ("i", "i'm", "i've", "i'll", "i'd", "i’m", "i’ve", "i’ll", "i’d"):
        core = "I" + core[1:]
    if low in ("a.m", "p.m") and not trail.startswith("."):
        trail = "." + trail
    return lead + core + trail


def _add_full_stop(token: str, mark: str) -> str:
    """Append a sentence end, replacing a trailing comma/semicolon and keeping closing quotes."""
    lead, core, trail = split_affixes(token)
    if not core:
        return token
    closers = "".join(ch for ch in trail if ch in CLOSERS)
    other = "".join(ch for ch in trail if ch not in CLOSERS)
    if other and (other[-1] in SENTENCE_FINAL or other.endswith("…")):
        return token
    other = other.rstrip(",;:，、；：،؛-–— ")
    return lead + core + other + mark + closers


#: Capitalised forms of these, right after a word without punctuation, mean Whisper started a
#: new sentence but forgot the full stop ("...like a druggie She was just...").
_EN_SENTENCE_STARTERS = frozenset(
    "she he it they we you the and but so what when where why how this that there these those "
    "my his our their okay ok well yes no yeah now then because if oh".split())


def _casing_breaks(out: list[Word], lex, mark: str) -> None:
    """English only: add the missing full stop before a capitalised sentence starter."""
    for k in range(len(out) - 1):
        left, right = out[k].text, out[k + 1].text
        lead, core, trail = split_affixes(right)
        if not core or lead or not core[0].isupper() or core.lower() not in _EN_SENTENCE_STARTERS:
            continue
        if core.isupper() and len(core) > 1:
            continue                                    # "IT", "OK" in all caps: not evidence
        if split_affixes(left)[2] or not split_affixes(left)[1]:
            continue                                    # left already has punctuation
        # After a function word ("told the | Police") or a capitalised word (a name: "Dina | She")
        # the capital is not reliable evidence.
        if core_of(left) in lex.no_end or not starts_lower(left):
            continue
        out[k].text = _add_full_stop(left, mark)


def heuristic_restore(words: list[Word], language: str, min_run: int = MIN_RUN,
                      pause: float = HEURISTIC_PAUSE, casing: bool = True) -> list[Word]:
    """Dependency-free punctuation restoration for long unpunctuated runs.

    Only runs of at least ``min_run`` words without a sentence end are touched, so properly
    punctuated text is never altered. Inside such a run:

    1. English true-casing of "i"/"i'm"... and "a.m" -> "a.m." (Whisper's lowercase mode).
    2. A sentence end is added at every pause >= ``pause`` seconds, unless the word before it
       is a function word ("the", "to", "my", "and"...) - a speaker who pauses after "the" is
       hesitating, not finishing - or the piece would be a single word without a strong pause.
    3. Parts still longer than ``SECOND_PASS_RUN`` words get a sentence end at their longest
       remaining pause >= ``SECOND_PASS_PAUSE`` (repeatedly), with the same restrictions.
    4. For cased scripts the word after an added sentence end, and the first word of the run,
       are capitalised.

    5. English, anywhere (``casing=True``): a capitalised sentence starter ("She", "The", "And",
       "So"...) right after a lowercase word without punctuation gets the missing full stop.
       Whisper capitalises such words because it starts a new segment there, but sometimes
       forgets the full stop at the end of the previous one.

    For scripts without a full stop (Thai, Lao) nothing is inserted.
    """
    out = [Word(w.text, w.start, w.end, w.prob) for w in words]
    base = _base(language)
    mark = _FULL_STOP.get(language, _FULL_STOP.get(base, "."))
    lex = lexicon_for(language)
    if casing and base == "en":
        _casing_breaks(out, lex, ".")
    runs = unpunctuated_runs(out, min_run)
    if not runs:
        return out

    def gap(k: int) -> float:               # pause after out[k]
        return max(0.0, out[k + 1].start - out[k].end) if k + 1 < len(out) else math.inf

    def allowed(k: int, last_break: int, run_end: int, need: float) -> bool:
        if gap(k) < need:
            return False
        if core_of(out[k].text) in lex.no_end:
            return False
        left_len, right_len = k - last_break + 1, run_end - k - 1
        strong = gap(k) >= 1.5
        min_side = 1 if strong else 2
        return left_len >= min_side and right_len >= min_side

    for a, b in runs:
        if base == "en":
            for k in range(a, b):
                out[k].text = _english_truecase(out[k].text)
        if mark is None:
            continue
        # The run's end word (b) already has sentence punctuation, or the stream ends at b.
        run_end = b
        breaks: list[int] = []
        last = a
        for k in range(a, b - 1):
            if allowed(k, last, run_end, pause):
                breaks.append(k)
                last = k + 1
        # Second pass: split parts that are still very long at their best weaker pause.
        changed = True
        while changed:
            changed = False
            edges = [a - 1] + breaks + [b - 1]
            for s_prev, s_end in zip(edges, edges[1:]):
                s0 = s_prev + 1
                if s_end - s0 + 1 < SECOND_PASS_RUN:
                    continue
                cands = [k for k in range(s0 + 2, s_end - 2)
                         if allowed(k, s0, s_end + 1, SECOND_PASS_PAUSE)]
                if cands:
                    k = max(cands, key=lambda x: (gap(x), -abs((x - s0) - (s_end - x))))
                    breaks.append(k)
                    breaks.sort()
                    changed = True
                    break
        cased = bool(out[a].text) and is_cased(first_letter(out[a].text) or "a")
        for k in breaks:
            out[k].text = _add_full_stop(out[k].text, mark)
            if k + 1 < len(out) and is_cased(first_letter(out[k + 1].text) or "1"):
                out[k + 1].text = capitalize_first(out[k + 1].text)
        if cased and is_cased(first_letter(out[a].text) or "1") and (a == 0 or has_sentence_final(out[a - 1].text)):
            out[a].text = capitalize_first(out[a].text)
    return out


__all__ = ["needs_restoration", "restore", "apply_restored_text", "heuristic_restore",
           "unpunctuated_runs", "model_supports", "MODEL_LANGUAGES"]

