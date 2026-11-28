"""Fallback alignment: split one translated sentence into N pieces matching the source chunks.

Used when a translator cannot (NLLB) or did not (LLM validation failure) return one segment per
source chunk. Each piece will be shown while its source chunk is spoken, so the split should:

* follow the source proportions (a chunk with 30% of the source characters gets ~30% of the
  translation; durations are used when the chunk texts are empty);
* snap to punctuation (a comma near the proportional point is a much better cut) and never cut
  after a function word or between a number and its unit, when a nearby alternative exists;
* work on words for spaced scripts and on grapheme units for Chinese/Japanese/Thai, never
  breaking before closing punctuation;
* always return exactly N strings, each non-empty whenever there are at least N units.

The cut positions are chosen jointly by dynamic programming, so one good snap does not push
the following cuts out of place.
"""
from __future__ import annotations

import math
from typing import Sequence

from ..models import Chunk
from .linebreak import _phrase_spaced, no_end_words
from .segment import (CLAUSE_PUNCT, LEADING_FORBIDDEN, NO_LINE_START, OPENERS, SENTENCE_FINAL,
                      core_of, is_number_token, lang_no_space, lexicon_for, looks_no_space,
                      strip_bidi, tokenize_display, trailing_punct, visual_length)


def _units(text: str, no_space: bool) -> list[tuple[str, bool]]:
    """(unit, space_before) pairs; see linebreak for the same idea."""
    if not no_space:
        return [(w, i > 0) for i, w in enumerate(text.split())]
    out: list[tuple[str, bool]] = []
    for pi, piece in enumerate(text.split()):
        for ui, u in enumerate(tokenize_display(piece, no_space=True)):
            out.append((u, pi > 0 and ui == 0))
    return out


def _join(units: Sequence[tuple[str, bool]], no_space: bool) -> str:
    if not no_space:
        return " ".join(u for u, _ in units)
    return "".join((" " if i and sp else "") + u for i, (u, sp) in enumerate(units))


def _cut_cost(units: Sequence[tuple[str, bool]], k: int, no_space: bool, no_end: frozenset[str],
              lang: str) -> float:
    """Cost of cutting before units[k] (negative = attractive). In units of 'relative distance'."""
    left, right = units[k - 1][0], units[k][0]
    c = 0.0
    if right[0] in LEADING_FORBIDDEN or right[0] in NO_LINE_START or right[0] == "…":
        c += 50.0
    if left[-1] in OPENERS and left[-1] not in "\"'":
        c += 50.0
    p = trailing_punct(left)
    if p:
        if p[-1] in SENTENCE_FINAL or p.endswith("…"):
            c -= 0.7
        elif p[-1] in CLAUSE_PUNCT:
            c -= 0.5
    elif left[-1] in "-–—":
        c -= 0.3
    if no_space and units[k][1]:
        c -= 0.8 if _phrase_spaced(lang, left + right) else 0.4
    if not p and core_of(left) in no_end:
        c += 0.6
    lex = lexicon_for(lang)
    if not p and is_number_token(left, lex) and (core_of(right) in lex.units or is_number_token(right, lex)):
        c += 0.6
    return c


def split_text(text: str, weights: Sequence[float], lang: str) -> list[str]:
    """Split ``text`` into ``len(weights)`` pieces with lengths proportional to ``weights``.

    Pieces are non-empty whenever the text has at least as many units (words or characters) as
    pieces; otherwise the units go to the pieces whose proportional ranges contain them and the
    remaining pieces are "".
    """
    n = len(weights)
    if n == 0:
        return []
    text = " ".join(strip_bidi(text or "").split())
    if n == 1:
        return [text]
    no_space = lang_no_space(lang) or looks_no_space(text)
    units = _units(text, no_space)
    m = len(units)
    w = [max(0.0, float(x)) for x in weights]
    if sum(w) <= 0:
        w = [1.0] * n
    tot_w = sum(w)
    targets, acc = [], 0.0
    for x in w[:-1]:
        acc += x
        targets.append(acc / tot_w)          # cumulative fraction at each cut

    if m == 0:
        return [""] * n
    lens = [visual_length(u) + (1 if (i and (not no_space or sp)) else 0)
            for i, (u, sp) in enumerate(units)]
    total = float(sum(lens)) or 1.0
    cum = [0.0]
    for L in lens:
        cum.append(cum[-1] + L)

    if m < n:
        # Not enough units: place each unit in the piece containing its centre, keeping order
        # and at most one unit per piece.
        out = [""] * n
        bounds = [0.0] + targets + [1.0]
        prev = -1
        for u in range(m):
            centre = (cum[u] + cum[u + 1]) / 2 / total
            piece = next(i for i in range(n) if bounds[i] <= centre <= bounds[i + 1] or i == n - 1)
            piece = max(piece, prev + 1)
            piece = min(piece, n - (m - u))
            out[piece] = _join([units[u]], no_space)
            prev = piece
        return out

    no_end = no_end_words(lang)
    ccost = [0.0] * (m + 1)
    for k in range(1, m):
        ccost[k] = _cut_cost(units, k, no_space, no_end, lang)
    # Deviation is measured relative to the average piece size, squared: being 20% of a piece
    # off costs 0.16, so a comma (-0.5) wins up to ~35% of a piece away, a function word (+0.6)
    # is avoided if a neutral cut lies within ~40%.
    piece_size = total / n

    def dev(k: int, t: float) -> float:
        d = abs(cum[k] - t * total) / piece_size
        # Quadratic near the target, linear far away (keeps huge texts numerically tame).
        return 4.0 * d * d if d <= 1 else 4.0 * (2 * d - 1)

    # DP: best[c][k] = min cost with cut number c (1-based) placed before unit k.
    INF = math.inf
    best = [[INF] * (m + 1) for _ in range(n)]
    back = [[0] * (m + 1) for _ in range(n)]
    for k in range(1, m - (n - 1) + 1):
        best[1][k] = dev(k, targets[0]) + ccost[k]
    for c in range(2, n):
        run_min, run_arg = INF, 0
        for k in range(c, m - (n - c) + 1):
            # previous cut at k' in [c-1, k-1]
            kp = k - 1
            if best[c - 1][kp] < run_min:
                run_min, run_arg = best[c - 1][kp], kp
            if run_min < INF:
                best[c][k] = run_min + dev(k, targets[c - 1]) + ccost[k]
                back[c][k] = run_arg
    last_c = n - 1
    k_best = min(range(last_c, m), key=lambda k: best[last_c][k])
    cuts = [k_best]
    for c in range(last_c, 1, -1):
        cuts.append(back[c][cuts[-1]])
    cuts.reverse()
    edges = [0] + cuts + [m]
    return [_join(units[a:b], no_space) for a, b in zip(edges, edges[1:])]


def split_translation(text: str, source_chunks: list[Chunk], target_lang: str) -> list[str]:
    """Split a translated sentence into exactly ``len(source_chunks)`` pieces.

    Weights are the source chunks' character lengths (translations scale roughly with source
    length); when the chunk texts are empty, their durations are used instead.
    """
    if not source_chunks:
        return []
    weights = [float(visual_length(c.text or "")) for c in source_chunks]
    if sum(weights) <= 0:
        weights = [max(0.0, c.end - c.start) for c in source_chunks]
    return split_text(text, weights, target_lang)
