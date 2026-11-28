"""Job configuration. Every setting the GUI exposes lives here.

All dataclasses round-trip through plain dicts (JSON). ``from_dict`` ignores unknown keys
and fills missing ones with defaults, so settings files from older/newer versions load.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from . import APP_ID

T = TypeVar("T")


def _from_dict(cls: type[T], data: dict | None) -> T:
    """Build ``cls`` from a dict: unknown keys ignored, missing keys use defaults."""
    data = data or {}
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if f.name not in data:
            continue
        val = data[f.name]
        nested_cls = _NESTED.get((cls.__name__, f.name))
        if nested_cls is not None:
            val = _from_dict(nested_cls, val if isinstance(val, dict) else {})
        kwargs[f.name] = val
    return cls(**kwargs)


# ----------------------------------------------------------------------------- transcription
@dataclass
class TranscriptionConfig:
    model: str = "large-v3"            # faster-whisper size name, HF repo id, or local CT2 folder
    language: str = "auto"             # "auto" or ISO 639-1 code
    device: str = "auto"               # auto | cuda | cpu
    compute_type: str = "auto"         # auto | float16 | int8_float16 | int8 | float32
    beam_size: int = 5
    vad: bool = True
    vad_threshold: float = 0.35
    vad_min_silence_ms: int = 400
    vad_speech_pad_ms: int = 200
    names_and_terms: str = ""          # free text: names, brands, jargon. Used as prompt + hotwords
    audio_cleanup: bool = True         # high-pass + loudness normalisation before Whisper
    batched: bool = False              # faster but slightly less accurate (BatchedInferencePipeline)
    batch_size: int = 8
    punctuation: str = "auto"          # auto | always | off  (punctuation restoration model)
    punctuation_model: str = "1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase"


# ----------------------------------------------------------------------------- translation
TRANSLATION_BACKENDS = ("none", "ollama", "openai", "transformers", "nllb")


@dataclass
class TranslationConfig:
    backend: str = "ollama"            # see TRANSLATION_BACKENDS; "none" = original language only
    model: str = "qwen3:8b"            # model name/id for the chosen backend
    base_url: str = ""                 # ollama: http://localhost:11434 ; openai-compatible: https://api.openai.com/v1
    api_key: str = ""                  # openai-compatible only; falls back to env OPENAI_API_KEY
    quantization: str = "4bit"         # transformers backend: 4bit | 8bit | none
    target_languages: list[str] = field(default_factory=list)   # ISO 639-1 codes
    video_context: str = ""            # "Police interview from a true-crime documentary" etc.
    custom_instructions: str = ""      # extra rules appended to the prompt
    glossary: str = ""                 # lines "source term = target term" (applies to all langs)
    refine: bool = False               # second proofreading pass (slower, better)
    batch_size: int = 8                # sentences per LLM request
    context_sentences: int = 4         # previous sentences shown as context
    temperature: float = 0.1
    max_retries: int = 2
    request_timeout: int = 300         # seconds, network backends


# ----------------------------------------------------------------------------- segmentation
@dataclass
class SegmentationConfig:
    max_chars_per_line: int = 42       # 0 = per-language default from languages.py
    max_lines: int = 2
    max_cue_duration: float = 7.0
    min_cue_duration: float = 1.0
    min_gap: float = 0.084             # ~2 frames at 24 fps between consecutive cues
    lead_in: float = 0.05              # show a cue slightly before the first word
    linger: float = 0.35               # keep a cue up slightly after the last word
    close_gap: float = 0.6             # gaps shorter than this are closed (no flicker)
    chunk_pause: float = 1.0           # silence >= this forces a new cue inside a sentence
    sentence_pause: float = 3.0        # silence >= this forces a new sentence
    max_sentence_words: int = 60            # safety cap for run-on speech
    reading_speed_cps: float = 0.0     # 0 = per-language default


# ----------------------------------------------------------------------------- style
@dataclass
class StyleConfig:
    preset: str = "Classic"
    font: str = "Arial"
    font_file: str = ""                # optional .ttf/.otf file for burning (copied to a fonts dir)
    size_pct: float = 5.2              # font size as % of video height (resolution independent)
    bold: bool = False
    italic: bool = False
    primary_color: str = "#FFFFFF"     # #RRGGBB
    outline_color: str = "#000000"
    outline_width: float = 2.5         # px at 1080p, scaled with resolution
    shadow: float = 1.0                # px at 1080p
    shadow_color: str = "#000000"
    shadow_opacity: float = 0.6        # 0..1
    background: str = "none"           # none | box
    box_color: str = "#000000"
    box_opacity: float = 0.65          # 0..1
    box_padding: float = 6.0           # px at 1080p
    position: str = "bottom"           # bottom | middle | top
    margin_v_pct: float = 6.0          # vertical margin, % of height
    margin_h_pct: float = 8.0          # horizontal margin, % of width
    bilingual: bool = False            # burn original language small above the translation
    secondary_size_pct: float = 3.8
    secondary_color: str = "#FFE680"


# ----------------------------------------------------------------------------- output
@dataclass
class OutputConfig:
    output_dir: str = ""               # "" = "<video folder>/<video name> - subtitles"
    write_srt: bool = True
    write_vtt: bool = False
    write_ass: bool = False
    include_source: bool = True        # also write the original-language subtitles
    burn: bool = False                 # hard subtitles (re-encodes video)
    burn_languages: list[str] = field(default_factory=list)  # codes; "src" = original language
    embed: bool = False                # soft subtitle tracks (no re-encode, user can toggle)
    embed_container: str = "mkv"       # mkv | mp4
    video_encoder: str = "auto"        # auto | libx264 | h264_nvenc | hevc_nvenc | h264_videotoolbox | h264_qsv | h264_amf
    quality_crf: int = 18              # lower = better/larger (x264 CRF; mapped to CQ for nvenc)
    encoder_preset: str = "medium"
    rtl_marks: bool = True             # add U+200F to RTL lines so punctuation sits correctly
    keep_work_files: bool = True       # keep .lisan/ cache (transcript + translation cache) for resume


@dataclass
class JobConfig:
    transcription: TranscriptionConfig = field(default_factory=TranscriptionConfig)
    translation: TranslationConfig = field(default_factory=TranslationConfig)
    segmentation: SegmentationConfig = field(default_factory=SegmentationConfig)
    style: StyleConfig = field(default_factory=StyleConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    review_transcript: bool = False    # GUI: pause after transcription to let the user edit

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "JobConfig":
        return _from_dict(cls, d)

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "JobConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


_NESTED = {
    ("JobConfig", "transcription"): TranscriptionConfig,
    ("JobConfig", "translation"): TranslationConfig,
    ("JobConfig", "segmentation"): SegmentationConfig,
    ("JobConfig", "style"): StyleConfig,
    ("JobConfig", "output"): OutputConfig,
}


# ----------------------------------------------------------------------------- paths
def user_config_dir() -> Path:
    """Per-user settings folder (created on demand)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_path() -> Path:
    return user_config_dir() / "settings.json"


def default_output_dir(video: str | Path) -> Path:
    v = Path(video)
    return v.parent / f"{v.stem} - subtitles"


def resolve_output_dir(video: str | Path, cfg: OutputConfig) -> Path:
    """Output folder for one video. A custom dir gets a per-video subfolder so batches don't collide."""
    if cfg.output_dir.strip():
        return Path(cfg.output_dir).expanduser() / Path(video).stem
    return default_output_dir(video)


def work_dir(out_dir: str | Path) -> Path:
    """Hidden cache folder inside the output folder (transcript, translation cache, logs)."""
    return Path(out_dir) / ".lisan"


# Public helper for sub-configs, e.g. dataclass_from_dict(StyleConfig, {...})
dataclass_from_dict = _from_dict
