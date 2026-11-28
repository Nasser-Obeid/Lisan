#!/usr/bin/env python3
"""Before/after comparison of subtitle segmentation on the user's real file.

    python tools/demo_resegment.py [--all] [--srt "reference/Timeline 1.en.srt"] [--out tools/demo_output.txt]

The input is the English SRT produced by the old script. Its cues are turned back into a word
stream (each word gets a time slot inside its cue proportional to its length, exactly like the
old script's ``synth_words``), then the stream is re-segmented with Lisan's pipeline:
sanitize_words -> punctuation restoration -> build_sentences -> plan_all -> build_cues.

The punctuation model (``punctuators``) is not installed where this demo was generated, so the
dependency-free heuristic restoration is used. With the model, the long lowercase stretches also
get commas, question marks and true-casing, and the result is better still.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lisan.config import SegmentationConfig  # noqa: E402
from lisan.core import punctuate, segment, timing, writers  # noqa: E402
from lisan.core.segment import core_of  # noqa: E402
from lisan.models import Cue, Word  # noqa: E402

DEFAULT_SRT = Path("/home/claude/reference/Timeline 1.en.srt")
DEFAULT_AR = Path("/home/claude/reference/Timeline 1.ar.srt")
BAD_ENDINGS = {"the", "a", "an", "to", "of", "my", "your", "her", "his", "with", "in", "on", "at",
               "and", "when", "that", "is", "was", "i", "for", "from"}


def synth_words(cues: list[Cue]) -> list[Word]:
    """Cue texts -> words timed proportionally to their length inside each cue."""
    words: list[Word] = []
    for c in cues:
        toks = c.text.split()
        if not toks:
            continue
        total = sum(len(t) + 1 for t in toks)
        t = c.start
        for tok in toks:
            d = (c.end - c.start) * (len(tok) + 1) / total
            words.append(Word(tok, round(t, 3), round(t + d, 3)))
            t += d
    return words


def old_sentences(words: list[Word]) -> list[str]:
    """The old script's translation units: '.?!' (minus a few abbreviations), a 1.2 s silence,
    or 45 words - reproduced here only for the comparison."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w.text)
        gap = words[i + 1].start - w.end if i + 1 < len(words) else 999
        t = w.text.lower()
        end = w.text.endswith((".", "?", "!", "…")) and t not in {"mr.", "mrs.", "dr.", "a.m.", "p.m."}
        if end or gap >= 1.2 or len(cur) >= 45:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def resegment(cues: list[Cue], cfg: SegmentationConfig, lang: str = "en"):
    words = segment.sanitize_words(synth_words(cues))
    words = punctuate.heuristic_restore(words, lang)
    sentences = segment.build_sentences(words, cfg, lang)
    segment.plan_all(sentences, cfg, lang)
    return sentences, timing.build_cues(sentences, None, cfg, lang)


def _fmt(c: Cue) -> str:
    return f"{writers.srt_timestamp(c.start)[3:]} - {writers.srt_timestamp(c.end)[3:]}  " + \
        c.text.replace("\n", " / ")


def _bad_end(text: str) -> bool:
    toks = text.split()
    return bool(toks) and core_of(toks[-1]) in BAD_ENDINGS and toks[-1][-1] not in ".?!,"


def stats(cues: list[Cue], cfg: SegmentationConfig) -> dict:
    n = len(cues)
    short = sum(1 for c in cues if c.end - c.start < cfg.min_cue_duration - 1e-6)
    one_word = sum(1 for c in cues if len(c.text.split()) == 1)
    bad = sum(1 for c in cues if _bad_end(c.text))
    # Blank flashes: the screen goes empty for a moment during continuous speech.
    flashes = sum(1 for a, b in zip(cues, cues[1:]) if 0.1 <= b.start - a.end < cfg.close_gap)
    return {"cues": n, "one-word cues": one_word, "shorter than min duration": short,
            "ending on a function word": bad, "blank flashes (0.1-0.6 s)": flashes}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--srt", default=str(DEFAULT_SRT))
    ap.add_argument("--out", default=str(ROOT / "tools" / "demo_output.txt"))
    ap.add_argument("--all", action="store_true", help="show the whole file, not only 0-4 minutes")
    ap.add_argument("--until", type=float, default=240.0)
    args = ap.parse_args(argv)

    cfg = SegmentationConfig()
    before = writers.read_srt(args.srt)
    sentences, after = resegment(before, cfg)
    until = float("inf") if args.all else args.until

    out: list[str] = []
    w = out.append
    w("=" * 100)
    w("Lisan re-segmentation demo: 'Timeline 1.en.srt' (old script) vs Lisan's segmentation")
    w("NOTE: the punctuation-restoration model (punctuators) is not installed in this environment,")
    w("      so the pause-based HEURISTIC fallback was used. With the model installed, the long")
    w("      lowercase stretches also get commas, question marks and proper casing.")
    w("Word timings are synthesised from the old cues (proportional to word length), so pauses")
    w("exist only where the old file had gaps between cues. Single-word cues such as 'How' or 'I'")
    w("remain where the old file shows a real silence of 1 s or more after the word.")
    w("=" * 100)
    w("")
    sb, sa = stats(before, cfg), stats(after, cfg)
    w(f"{'whole file':<30}{'before':>10}{'after':>10}")
    for k in sb:
        w(f"{k:<30}{sb[k]:>10}{sa[k]:>10}")
    w(f"{'sentences (translation units)':<30}{'':>10}{len(sentences):>10}")
    w("")
    w("-" * 100)
    w("BEFORE (old script)" + (" - first %d s" % until if until != float('inf') else ""))
    w("-" * 100)
    for c in before:
        if c.start <= until:
            w(_fmt(c))
    w("")
    w("-" * 100)
    w("AFTER (Lisan)" + (" - first %d s" % until if until != float('inf') else ""))
    w("-" * 100)
    for c in after:
        if c.start <= until:
            w(_fmt(c))
    w("")
    w("-" * 100)
    w("TRANSLATION UNITS BEFORE (old script: each line was translated on its own, then the")
    w("translation was cut again by character count)")
    w("-" * 100)
    for i, s_old in enumerate(old_sentences(synth_words(before))):
        w(f"[{i:3d}] {s_old}")
        if i >= 14 and until != float("inf"):
            w("      ...")
            break
    w("")
    w("-" * 100)
    w("SENTENCES AFTER (what the translator receives; ' | ' marks the cue boundaries inside a")
    w("sentence; the translator returns one segment per cue, so no cue ever mixes two sentences)")
    w("-" * 100)
    for s in sentences:
        if s.start <= until:
            w(f"[{s.id:3d}] " + " | ".join(ch.text for ch in s.chunks))
    text = "\n".join(out) + "\n"
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
