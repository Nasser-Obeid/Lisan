"""Balanced line wrapping for subtitles (word-based, or character-based for no-space scripts).

Rules, in order of importance:

1. Text that fits on one line stays on one line (a cue reads fastest as one line).
2. Otherwise use the fewest lines that fit, up to ``max_lines`` (2 by default).
3. Never break before closing punctuation (。、，」 , . ? ...) or after an opening one (「 “ ¿ (),
   and never split a grapheme cluster or a Latin/digit run inside CJK text.
4. Never leave a single word on a line when it can be avoided.
5. Prefer breaking after punctuation, before conjunctions, and at spaces in Thai-style text.
6. Avoid ending a line on a function word (the Arabic particles from the original script, plus
   English, French, Spanish, German, Portuguese and Italian articles/prepositions/auxiliaries).
7. Balance the line lengths, with a slight preference for a shorter top line (bottom-heavy
   "pyramid" shape, the common broadcast convention, which keeps the eye near the bottom).

If the text cannot fit at all, the best balanced split with ``max_lines`` lines is returned;
nothing is ever truncated (timing.build_cues splits over-long cues in time beforehand).
"""
from __future__ import annotations

import math

from .segment import (CLAUSE_PUNCT, LEADING_FORBIDDEN, NO_LINE_START, OPENERS, SENTENCE_FINAL,
                      core_of, is_number_token, lang_no_space, lexicon_for, looks_no_space,
                      strip_bidi, tokenize_display, trailing_punct, visual_length)

#: Arabic words a line should not end on (from the original script's NO_END list).
ARABIC_NO_END = frozenset(
    "و ف ب ل ك في من إلى الى على عن أن إن ان لا ما لم لن قد ثم أو او هذا هذه ذلك التي الذي مع".split())
#: Arabic words a line may start with comfortably (conjunctions, relatives).
ARABIC_BREAK_BEFORE = frozenset("لكن ولكن ثم لأن لان عندما حيث بل أو او إذا اذا حتى بينما الذي التي "
                                "الذين كي لكي".split())

#: Extra per-language "do not end a line on" lists for languages without a segment lexicon.
LINE_NO_END: dict[str, frozenset[str]] = {
    "ar": ARABIC_NO_END,
    "fa": frozenset("و به از در با که را این آن برای تا".split()),
    "ur": frozenset("اور کے کی کا میں سے کو نے یہ وہ".split()),
}
LINE_BREAK_BEFORE: dict[str, frozenset[str]] = {"ar": ARABIC_BREAK_BEFORE}

#: Scripts where words are not separated but phrases are: a break inside a "word" is very bad,
#: so a break at a space gets a much stronger bonus than in Chinese/Japanese.
_PHRASE_SPACED = ("th", "lo", "km", "my")


def _phrase_spaced(lang: str, text: str) -> bool:
    if (lang or "").split("-")[0].lower() in _PHRASE_SPACED:
        return True
    return any(0x0E00 <= ord(ch) <= 0x0EFF or 0x1780 <= ord(ch) <= 0x17FF or 0x1000 <= ord(ch) <= 0x109F
               for ch in text)


_OVERFLOW = 1000.0
BALANCE_WEIGHT = 0.5
_FORBIDDEN = 1e6


def visual_len(text: str) -> int:
    """Character count ignoring RLM/LRM (and other format characters), line breaks and
    non-spacing combining marks. CJK limits in languages.py are already in characters."""
    return visual_length(text)


def no_end_words(lang: str) -> frozenset[str]:
    base = (lang or "").split("-")[0].lower()
    return LINE_NO_END.get(base) or lexicon_for(lang).no_end


def break_before_words(lang: str) -> frozenset[str]:
    base = (lang or "").split("-")[0].lower()
    lex = lexicon_for(lang)
    return LINE_BREAK_BEFORE.get(base) or lex.break_before


def _units(text: str, no_space: bool) -> list[tuple[str, bool]]:
    """(unit, space_before) pairs. Units are words, or grapheme units for no-space scripts."""
    out: list[tuple[str, bool]] = []
    if not no_space:
        return [(w, i > 0) for i, w in enumerate(text.split())]
    for pi, piece in enumerate(text.split()):
        for ui, u in enumerate(tokenize_display(piece, no_space=True)):
            out.append((u, pi > 0 and ui == 0))
    return out


def _join(units: list[tuple[str, bool]], no_space: bool) -> str:
    if not no_space:
        return " ".join(u for u, _ in units)
    parts = []
    for i, (u, sp) in enumerate(units):
        if i and sp:
            parts.append(" ")
        parts.append(u)
    return "".join(parts)


def _normalise(text: str, no_space: bool) -> str:
    """Remove existing line breaks (re-wrap from scratch) and collapse whitespace."""
    if not no_space:
        return " ".join(strip_bidi(text).split())
    lines = [" ".join(l.split()) for l in strip_bidi(text).splitlines()]
    out = ""
    for l in lines:
        if not l:
            continue
        if out and (out[-1].isascii() and out[-1].isalnum() and l[0].isascii() and l[0].isalnum()):
            out += " "
        out += l
    return out


def wrap(text: str, max_chars: int, max_lines: int, lang: str) -> str:
    """Wrap ``text`` into at most ``max_lines`` balanced lines joined with "\\n"."""
    no_space = lang_no_space(lang) or looks_no_space(text)
    text = _normalise(text, no_space)
    if not text:
        return ""
    max_chars = max(1, int(max_chars))
    units = _units(text, no_space)
    joined = _join(units, no_space)
    if max_lines <= 1 or len(units) < 2 or visual_len(joined) <= max_chars:
        return joined

    lens = [visual_len(u) for u, _ in units]
    total = visual_len(joined)
    no_end, brk_before = no_end_words(lang), break_before_words(lang)
    lex = lexicon_for(lang)
    m = len(units)
    space_bonus = 25.0 if (no_space and _phrase_spaced(lang, text)) else 6.0

    # Prefix sums: unit lengths, and spaces that stay inside a line.
    len_pre, sp_pre = [0], [0]
    for k in range(m):
        len_pre.append(len_pre[-1] + lens[k])
        sp_pre.append(sp_pre[-1] + (1 if k and (not no_space or units[k][1]) else 0))

    def line_len(i: int, j: int) -> int:
        return (len_pre[j] - len_pre[i]) + (sp_pre[j] - sp_pre[i + 1])

    # Boundary cost for a break before unit k (line ends with units[k-1]).
    bcost = [0.0] * (m + 1)
    for k in range(1, m):
        left, right = units[k - 1][0], units[k][0]
        c = 0.0
        if right[0] in LEADING_FORBIDDEN or right[0] in NO_LINE_START or right[0] == "…":
            c += _FORBIDDEN
        if left[-1] in OPENERS and left[-1] not in "\"'":
            c += _FORBIDDEN
        p = trailing_punct(left)
        if p:
            if p[-1] in SENTENCE_FINAL or p.endswith("…"):
                c -= 10.0
            elif p[-1] in CLAUSE_PUNCT:
                c -= 8.0
        elif left[-1] in "-–—":
            c -= 5.0
        if no_space and units[k][1]:
            c -= space_bonus                            # a real space (Thai phrases, Latin words)
        lc, rc = core_of(left), core_of(right)
        if not p and lc in no_end:
            c += 20.0
        if rc in brk_before:
            c -= 5.0
        elif rc in lex.break_before_weak:
            c -= 3.0
        elif not p and rc in lex.particles:
            c += 5.0                                    # "move / in", "pick / up"
        if not p and is_number_token(left, lex) and (core_of(right) in lex.units or is_number_token(right, lex)):
            c += 15.0
        bcost[k] = c

    def solve(n_lines: int) -> tuple[float, list[int]]:
        target = total / n_lines
        # best[l][j]: min cost covering units[0:j] with l lines
        best = [[math.inf] * (m + 1) for _ in range(n_lines + 1)]
        back = [[0] * (m + 1) for _ in range(n_lines + 1)]
        best[0][0] = 0.0
        for l in range(1, n_lines + 1):
            for j in range(l, m - (n_lines - l) + 1):
                for i in range(l - 1, j):
                    if best[l - 1][i] == math.inf:
                        continue
                    ll = line_len(i, j)
                    # Balance matters, but less than syntax (half a point per character).
                    c = BALANCE_WEIGHT * abs(ll - target)
                    if ll > max_chars:
                        c += _OVERFLOW + 10 * (ll - max_chars)
                    if not no_space and j - i == 1 and m >= 2 * n_lines:
                        c += 60.0                       # single-word line, avoidable
                    if no_space and ll <= 2 and total > 4:
                        c += 40.0                       # orphan character(s)
                    if l == 1 and n_lines >= 2 and ll > target:
                        c += 1.0                        # prefer a shorter top line
                    if j < m:
                        c += bcost[j]
                    c += best[l - 1][i]
                    if c < best[l][j]:
                        best[l][j], back[l][j] = c, i
        cuts, j = [], m
        for l in range(n_lines, 0, -1):
            cuts.append(j)
            j = back[l][j]
        return best[n_lines][m], sorted(cuts)

    chosen: list[int] | None = None
    for n_lines in range(2, max(2, max_lines) + 1):
        if n_lines > m:
            break
        cost, cuts = solve(n_lines)
        edges = [0] + cuts
        fits = all(line_len(a, b) <= max_chars for a, b in zip(edges, edges[1:]))
        chosen = cuts
        if fits:
            break
    if chosen is None:
        return joined
    edges = [0] + chosen
    return "\n".join(_join(units[a:b], no_space) for a, b in zip(edges, edges[1:]))
