"""Plain data structures shared by every part of Lisan.

Nothing in this module imports heavy libraries, so it is safe to use from the GUI
process, from worker subprocesses and from tests.

Data flow
---------
    video -> Word[] (transcription) -> Sentence[] (punctuation + sentence building)
          -> Chunk[] per sentence (cue planning on the SOURCE side, uses word timings)
          -> translated text per chunk (one string per chunk, per target language)
          -> Cue[] (line wrapping + timing finalisation) -> SubtitleTrack -> files/video
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

TRANSCRIPT_FORMAT_VERSION = 1


@dataclass
class Word:
    """One recognised word with timings in seconds.

    ``text`` keeps Whisper's own leading space convention stripped: it is the bare token
    including any punctuation attached to it (e.g. ``"again?"``).
    """
    text: str
    start: float
    end: float
    prob: float = 1.0

    def to_dict(self) -> dict:
        return {"text": self.text, "start": round(self.start, 3), "end": round(self.end, 3),
                "prob": round(self.prob, 3)}

    @classmethod
    def from_dict(cls, d: dict) -> "Word":
        return cls(text=d["text"], start=float(d["start"]), end=float(d["end"]),
                   prob=float(d.get("prob", 1.0)))


@dataclass
class Chunk:
    """A contiguous piece of a source sentence that will become ONE on-screen cue.

    ``word_start``/``word_end`` index into ``Sentence.words`` (end exclusive).
    """
    start: float
    end: float
    text: str
    word_start: int
    word_end: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Chunk":
        return cls(**{k: d[k] for k in ("start", "end", "text", "word_start", "word_end")})


@dataclass
class Sentence:
    """A full sentence: the unit of translation (fragments translate badly)."""
    id: int
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)   # filled by core.segment.plan_chunks
    edited: bool = False                                # True if the user changed it in the review editor

    def to_dict(self) -> dict:
        return {"id": self.id, "start": round(self.start, 3), "end": round(self.end, 3),
                "text": self.text, "edited": self.edited,
                "words": [w.to_dict() for w in self.words],
                "chunks": [c.to_dict() for c in self.chunks]}

    @classmethod
    def from_dict(cls, d: dict) -> "Sentence":
        return cls(id=int(d["id"]), start=float(d["start"]), end=float(d["end"]), text=d["text"],
                   words=[Word.from_dict(w) for w in d.get("words", [])],
                   chunks=[Chunk.from_dict(c) for c in d.get("chunks", [])],
                   edited=bool(d.get("edited", False)))


@dataclass
class Transcript:
    """Result of the transcription stage. Saved as JSON so later stages can be re-run."""
    language: str                     # ISO 639-1 code detected or forced (e.g. "en")
    duration: float                   # media duration in seconds
    sentences: list[Sentence] = field(default_factory=list)
    model: str = ""
    source_path: str = ""
    language_probability: float = 1.0

    def all_words(self) -> list[Word]:
        return [w for s in self.sentences for w in s.words]

    def to_dict(self) -> dict:
        return {"format": TRANSCRIPT_FORMAT_VERSION, "language": self.language,
                "duration": self.duration, "model": self.model, "source_path": self.source_path,
                "language_probability": self.language_probability,
                "sentences": [s.to_dict() for s in self.sentences]}

    @classmethod
    def from_dict(cls, d: dict) -> "Transcript":
        return cls(language=d["language"], duration=float(d.get("duration", 0.0)),
                   model=d.get("model", ""), source_path=d.get("source_path", ""),
                   language_probability=float(d.get("language_probability", 1.0)),
                   sentences=[Sentence.from_dict(s) for s in d.get("sentences", [])])

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)

    @classmethod
    def load(cls, path: str | Path) -> "Transcript":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


@dataclass
class Cue:
    """One subtitle event. ``text`` may contain ``\\n`` for line breaks (max ``max_lines``)."""
    start: float
    end: float
    text: str
    sentence_id: Optional[int] = None

    def to_dict(self) -> dict:
        return {"start": round(self.start, 3), "end": round(self.end, 3), "text": self.text,
                "sentence_id": self.sentence_id}


@dataclass
class SubtitleTrack:
    lang: str                 # ISO 639-1 code
    cues: list[Cue] = field(default_factory=list)
    is_source: bool = False   # True for the original-language track


@dataclass
class TranslationItem:
    """What a translator receives for one sentence: its source chunks in order."""
    sentence_id: int
    chunks: list[str]

    @property
    def text(self) -> str:
        return " ".join(c.strip() for c in self.chunks if c.strip())


@dataclass
class JobResult:
    video: str
    output_dir: str
    files: list[str] = field(default_factory=list)        # every file produced
    warnings: list[str] = field(default_factory=list)
    transcript_path: str = ""
    success: bool = True
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
