"""From planned chunks to final, well-timed cues.

``build_cues`` turns each sentence's chunks (and, for a translation, the translated text of each
chunk) into cues: empty translated segments are merged into a neighbour, a translated segment
too long for ``max_lines`` lines is split again in time, cues too short to be read are merged
with an adjacent cue when the result still fits, and lines are wrapped.

``finalize`` then fixes the timing, following the rules of professional subtitling:

* A cue appears ``lead_in`` before its first word (the eye needs a moment to find it) and stays
  ``linger`` after its last word (so the end of the sentence can be read).
* It is extended to the minimum duration and to the time needed to read it at the language's
  reading speed (characters per second), but never into the next cue (minus ``min_gap``), and
  never beyond ``max_cue_duration``. If a cue is still too short because the next one follows
  immediately, the next cue gives up its lead-in first.
* Gaps shorter than ``close_gap`` are closed by extending the earlier cue: subtitles that blink
  off for a fraction of a second during continuous speech are tiring to watch.
* A cue never stays on through a long silence for longer than reading needs.
* The result is sorted, monotonic and free of overlaps.

The input cue times are *speech* times (first word start, last word end); finalize adds the
display padding. RTL marks are added by the writers, not here.
"""
from __future__ import annotations

import math
from typing import Optional

from ..config import SegmentationConfig
from ..models import Chunk, Cue, Sentence
from .align import split_text, split_translation
from .linebreak import visual_len, wrap
from .segment import effective_cps, effective_line_chars

_MIN_VISIBLE = 0.2        # absolute floor for a cue squeezed between neighbours (s)


def _texts_for(sentence: Sentence, texts: Optional[dict], chunks: list[Chunk],
               lang: str) -> Optional[list[str]]:
    if texts is None:
        return [c.text for c in chunks]
    parts = texts.get(sentence.id)
    if parts is None:
        parts = texts.get(str(sentence.id))          # JSON caches have string keys
    if parts is None:
        return None
    if isinstance(parts, str):
        parts = [parts]
    parts = [("" if p is None else str(p)) for p in parts]
    if len(parts) != len(chunks):
        # Wrong segment count (should not happen after translator validation): re-split the
        # whole sentence proportionally rather than dropping or misplacing text.
        parts = split_translation(" ".join(p.strip() for p in parts if p.strip()), chunks, lang)
    return parts


def _split_long(start: float, end: float, text: str, max_chars: int, max_lines: int,
                lang: str) -> list[tuple[float, float, str]]:
    """Split a text too long for one cue into k >= 2 pieces, dividing the time proportionally
    to each piece's length. Word boundaries (or characters for no-space scripts) are respected."""
    cap = max_chars * max(1, max_lines)

    def fits(piece: str) -> bool:
        if visual_len(piece) > cap:
            return False
        return all(visual_len(l) <= max_chars for l in wrap(piece, max_chars, max_lines, lang).split("\n"))

    if fits(text):
        return [(start, end, text)]
    pieces = [text]
    k = max(2, math.ceil(visual_len(text) / cap))
    while True:
        cand = [p for p in split_text(text, [1.0] * k, lang) if p]
        if len(cand) < k:                    # cannot split further (too few words)
            pieces = cand or pieces
            break
        pieces = cand
        if all(fits(p) for p in pieces) or k >= 12:
            break
        k += 1
    if len(pieces) == 1:
        return [(start, end, pieces[0])]
    weights = [max(1, visual_len(p)) for p in pieces]
    total = float(sum(weights))
    out, t = [], start
    for p, w in zip(pieces, weights):
        t2 = t + (end - start) * w / total
        out.append((t, t2, p))
        t = t2
    return out


def build_cues(sentences: list[Sentence], texts: dict[int, list[str]] | None,
               cfg: SegmentationConfig, lang: str) -> list[Cue]:
    """Build the cues of one track.

    ``texts=None`` builds the original-language track from the chunk texts. Otherwise
    ``texts[sentence_id][i]`` is the translation of ``sentence.chunks[i]``; a sentence without
    an entry is left out of the track (no untranslated source text in a translated track).
    Sentences without chunks are shown as one chunk.
    """
    max_chars = effective_line_chars(cfg, lang)
    max_lines = max(1, int(cfg.max_lines or 2))
    cues: list[Cue] = []
    for s in sentences:
        chunks = list(s.chunks) or [Chunk(start=s.start, end=s.end, text=s.text, word_start=0,
                                          word_end=len(s.words))]
        parts = _texts_for(s, texts, chunks, lang)
        if parts is None:
            continue
        # Merge empty segments into a neighbour: the previous one if there is one (the
        # translator moved those words back), else the next one.
        merged: list[list] = []
        pending_start: Optional[float] = None
        for c, p in zip(chunks, parts):
            p = " ".join((p or "").split())
            if not p:
                if merged:
                    merged[-1][1] = max(merged[-1][1], c.end)
                elif pending_start is None:
                    pending_start = c.start
                continue
            st = c.start if pending_start is None else pending_start
            pending_start = None
            merged.append([st, c.end, p])
        for st, en, p in merged:
            for a, b, piece in _split_long(st, en, p, max_chars, max_lines, lang):
                cues.append(Cue(start=a, end=b, text=wrap(piece, max_chars, max_lines, lang),
                                sentence_id=s.id))
    cues.sort(key=lambda c: (c.start, c.end))
    cues = merge_short_cues(cues, cfg, lang, max_chars, max_lines)
    return finalize(cues, cfg, lang)


def merge_short_cues(cues: list[Cue], cfg: SegmentationConfig, lang: str,
                     max_chars: int, max_lines: int) -> list[Cue]:
    """Pair a cue that cannot stay on screen long enough to be read with a neighbour.

    A cue like "I do." or "Mm-hmm." (0.3-0.6 s of speech) followed at once by the next sentence
    would flash by: it cannot be extended without covering the next cue. The usual practice for
    such quick exchanges is one cue with one sentence per line ("I do." / "I really love my
    mother."). This is done only when

    * both cues are complete sentences, each on a single line that fits ``max_chars``
      (a sentence that was split into several cues is never re-glued to another one);
    * they are separated by less than ``close_gap`` (continuous speech);
    * the pair stays within ``max_cue_duration`` and ``max_lines >= 2``.

    The cue with the largest reading-time deficit is handled first; among its two neighbours the
    closer one (then the shorter result) wins. Input times are speech times.
    """
    if len(cues) < 2 or max_lines < 2:
        return cues
    cps = effective_cps(cfg, lang)
    min_dur = max(0.0, cfg.min_cue_duration)
    lead_in, min_gap = max(0.0, cfg.lead_in), max(0.0, cfg.min_gap)
    close_gap = max(0.0, cfg.close_gap)
    max_dur = cfg.max_cue_duration if cfg.max_cue_duration > 0 else math.inf
    out = [Cue(c.start, c.end, c.text, c.sentence_id) for c in cues]
    counts: dict = {}
    for c in out:
        counts[c.sentence_id] = counts.get(c.sentence_id, 0) + 1
    paired = [False] * len(out)

    def single(i: int) -> bool:
        c = out[i]
        return (not paired[i] and "\n" not in c.text and visual_len(c.text) <= max_chars
                and (c.sentence_id is None or counts.get(c.sentence_id, 0) == 1))

    while True:
        worst, worst_i = 0.0, -1
        for i, c in enumerate(out):
            if not single(i):
                continue
            need = max(min_dur, visual_len(c.text) / cps if cps > 0 else 0.0)
            nxt_start = out[i + 1].start if i + 1 < len(out) else math.inf
            available = nxt_start - min_gap - max(0.0, c.start - lead_in)
            deficit = need - available
            if deficit > worst:
                # Only candidates that actually have a usable neighbour.
                if any(_pairable(out, i, j, close_gap, max_dur) and single(j) for j in (i - 1, i + 1)):
                    worst, worst_i = deficit, i
        if worst_i < 0:
            return out
        i = worst_i
        options = []
        for j in (i - 1, i + 1):
            if _pairable(out, i, j, close_gap, max_dur) and single(j):
                a, b = (j, i) if j < i else (i, j)
                gap = out[b].start - out[a].end
                options.append((round(gap, 3), visual_len(out[j].text), a, b))
        _g, _l, a, b = min(options)
        out[a] = Cue(out[a].start, out[b].end, out[a].text + "\n" + out[b].text, out[a].sentence_id)
        del out[b]
        paired[a] = True
        del paired[b]


def _pairable(out: list[Cue], i: int, j: int, close_gap: float, max_dur: float) -> bool:
    if j < 0 or j >= len(out):
        return False
    a, b = (out[j], out[i]) if j < i else (out[i], out[j])
    return b.start - a.end < close_gap and b.end - a.start <= max_dur


def finalize(cues: list[Cue], cfg: SegmentationConfig, lang: str) -> list[Cue]:
    """Final timing pass (see the module docstring). Returns new Cue objects."""
    items = [Cue(c.start, max(c.end, c.start), c.text.strip("\n "), c.sentence_id)
             for c in cues if c.text and c.text.strip()]
    items.sort(key=lambda c: (c.start, c.end))
    n = len(items)
    if n == 0:
        return []
    cps = effective_cps(cfg, lang)
    lead_in, linger = max(0.0, cfg.lead_in), max(0.0, cfg.linger)
    min_gap = max(0.0, cfg.min_gap)
    min_dur = max(0.0, cfg.min_cue_duration)
    max_dur = cfg.max_cue_duration if cfg.max_cue_duration > 0 else math.inf
    close_gap = max(0.0, cfg.close_gap)

    s = [c.start for c in items]                     # speech start
    e = [c.end for c in items]                       # speech end
    start = [0.0] * n
    for i in range(n):
        st = max(0.0, s[i] - lead_in)
        if i:
            # The lead-in must not reach back into the previous cue's speech.
            st = min(s[i], max(st, e[i - 1] + min_gap))
        start[i] = max(st, start[i - 1] + 0.001) if i else st

    end = [0.0] * n
    for i in range(n):
        text_len = visual_len(items[i].text)
        need = max(min_dur, text_len / cps if cps > 0 else 0.0)
        cap_end = max(start[i] + max_dur, e[i])      # never cut the speech itself
        desired = min(max(e[i] + linger, start[i] + need), cap_end)
        if i + 1 < n:
            limit = start[i + 1] - min_gap
            if desired > limit and limit - start[i] < need:
                # Too short to read: let the next cue appear at its first word instead of
                # slightly before it (give up its lead-in), if that helps.
                room = max(limit, min(desired, s[i + 1] - min_gap))
                if room > limit:
                    start[i + 1] = room + min_gap
                    limit = room
            end_i = min(desired, limit)
            # Close short gaps (continuous speech): extend up to the next cue.
            gap = start[i + 1] - end_i
            if 0 < gap < close_gap and limit - start[i] <= max(max_dur, e[i] - start[i]):
                end_i = max(end_i, limit)
        else:
            end_i = desired
        if end_i < start[i] + _MIN_VISIBLE:
            # Squeezed by an (almost) simultaneous next cue: keep a minimal visible duration and
            # push the next cue instead of producing a zero-length or negative cue.
            end_i = start[i] + _MIN_VISIBLE
            if i + 1 < n and start[i + 1] < end_i + min_gap:
                start[i + 1] = end_i + min_gap
        end[i] = end_i

    return [Cue(start=round(start[i], 3), end=round(end[i], 3), text=items[i].text,
                sentence_id=items[i].sentence_id) for i in range(n)]
