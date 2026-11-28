# Configuration reference (job presets)

A **job preset** is a `.json` file that holds every Lisan setting. Create one in the app with
**File > Save job preset...**, load it with **File > Load job preset...**, or use it from the
command line with `--config job.json` (and write one with `--save-config job.json`, see [CLI.md](CLI.md)).

- Every field is optional. **Missing fields get their default**, and unknown fields are ignored,
  so presets from older or newer versions of Lisan still load. A preset can be as small as:

  ```json
  {"translation": {"target_languages": ["ar", "fr"]}, "output": {"burn": true, "burn_languages": ["ar"]}}
  ```

- The file is UTF-8 JSON. Strings with several lines (like the glossary) use `\n`.
- Lisan remembers your current settings itself, in `settings.json` in the settings folder
  (**Tools > Open settings folder**). You do not need a preset for that.
- A preset can contain your API key (`translation.api_key`). Remove it before sharing a preset.

The defaults below are generated from `lisan/config.py` (`JobConfig().to_dict()`), so they are exact
for this version of Lisan.

## Contents

- [`transcription`](#transcription): Models tab, Transcription section
- [`translation`](#translation): Models tab, Translation section
- [`segmentation`](#segmentation): Timing tab
- [`style`](#style): Subtitle Style tab
- [`output`](#output): Languages & Output tab; the encoder fields are under Video encoding on the Timing tab
- [`review_transcript`](#review_transcript)
- [Full default preset](#full-default-preset)

## transcription

Transcription: speech to text. In the app: Models tab, Transcription section.

| Field | Default | Description |
|---|---|---|
| `model` | `"large-v3"` | Whisper model: a faster-whisper size name (`large-v3`, `large-v3-turbo`, `distil-large-v3`, `medium`, `small`, `base`, `tiny`), a Hugging Face repo id, or a local CTranslate2 folder. GUI: Model. CLI: `--whisper`. |
| `language` | `"auto"` | Spoken language: `auto` or an ISO 639-1 code (`en`, `ar`...). GUI: Spoken language. CLI: `--from`. |
| `device` | `"auto"` | `auto`, `cuda` or `cpu`. GUI: Device. CLI: `--device`. |
| `compute_type` | `"auto"` | `auto`, `float16`, `int8_float16`, `int8` or `float32`. `auto` picks the best that fits in memory and falls back automatically. |
| `beam_size` | `5` | Whisper beam search width. Higher can be slightly more accurate and is slower. |
| `vad` | `true` | Use voice activity detection to skip silence and music (also prevents invented text in silent parts). |
| `vad_threshold` | `0.35` | Speech probability needed to count as speech (0-1). Lower catches quiet speech, higher ignores more noise. |
| `vad_min_silence_ms` | `400` | Silence (ms) needed to split speech regions. |
| `vad_speech_pad_ms` | `200` | Padding (ms) kept around each speech region. |
| `names_and_terms` | `""` | Names, brands and jargon, used as a hint for Whisper. GUI: Names & terms (optional). CLI: `--terms`. |
| `audio_cleanup` | `true` | High-pass filter and loudness normalisation before Whisper (the old script's `--no-preprocess` = `false`). |
| `batched` | `false` | Batched inference: faster, slightly less accurate, more VRAM. GUI: Fast mode (batched, slightly less accurate). |
| `batch_size` | `8` | Batch size for batched inference. |
| `punctuation` | `"auto"` | Punctuation restoration: `auto`, `always` or `off`. GUI: Fix missing punctuation. CLI: `--punctuation`. |
| `punctuation_model` | `"1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase"` | Hugging Face id of the punctuation model (used by the `punctuators` package). |

## translation

Translation. In the app: Models tab, Translation section.

| Field | Default | Description |
|---|---|---|
| `backend` | `"ollama"` | Engine: `ollama`, `openai` (any OpenAI-compatible API), `transformers`, `nllb` or `none`. GUI: Engine. CLI: `--translator`. |
| `model` | `"qwen3:8b"` | Model for the engine (`qwen3:8b`, `gpt-4.1-mini`, `Qwen/Qwen3-14B`, `facebook/nllb-200-distilled-600M`...). CLI: `--model`. |
| `base_url` | `""` | Server address. Empty = the engine's default (Ollama `http://localhost:11434`; OpenAI-compatible `https://api.openai.com/v1`). CLI: `--base-url`. |
| `api_key` | `""` | API key for `openai`. Empty = the `OPENAI_API_KEY` environment variable. **Remove it before sharing a preset.** CLI: `--api-key`. |
| `quantization` | `"4bit"` | Transformers engine only: `4bit`, `8bit` or `none`. |
| `target_languages` | `[]` | List of target language codes, for example `["ar", "fr"]`. Empty = original language only. GUI: Translate to. CLI: `--to`. |
| `video_context` | `""` | What the video is about. GUI: What is the video about? (helps accuracy). CLI: `--context`. |
| `custom_instructions` | `""` | Extra rules for the translator. GUI: Extra instructions. CLI: `--instructions`. |
| `glossary` | `""` | Glossary text: lines `source term = translation`, separated by `\n`. Applies to all target languages. GUI: Glossary. CLI: `--glossary FILE`. |
| `refine` | `false` | Second proofreading pass. GUI: Proofreading pass (slower, higher quality). CLI: `--refine`. |
| `batch_size` | `8` | Sentences per LLM request (halved automatically on out-of-memory). GUI: Advanced > Batch size. |
| `context_sentences` | `4` | How many previous sentences are shown to the translator as context. |
| `temperature` | `0.1` | Sampling temperature. Keep it low for faithful translation. GUI: Advanced > Temperature. |
| `max_retries` | `2` | Retries per batch before the fallbacks are used. |
| `request_timeout` | `300` | Seconds to wait for one request (network engines). |

## segmentation

Segmentation: subtitle splitting and timing. In the app: Timing tab.

| Field | Default | Description |
|---|---|---|
| `max_chars_per_line` | `42` | Maximum characters per line. `0` = each language's own default (40 Arabic, 18 Chinese, 20 Japanese, 42 most others). |
| `max_lines` | `2` | Maximum lines per subtitle. |
| `max_cue_duration` | `7.0` | Maximum seconds on screen. |
| `min_cue_duration` | `1.0` | Minimum seconds on screen. |
| `min_gap` | `0.084` | Minimum gap in seconds between two subtitles (about 2 frames at 24 fps). Not shown in the GUI. |
| `lead_in` | `0.05` | Seconds a subtitle appears before its first word (Show before speech). |
| `linger` | `0.35` | Seconds a subtitle stays after its last word (Keep after speech). |
| `close_gap` | `0.6` | Gaps shorter than this (seconds) are closed so subtitles do not flicker. |
| `chunk_pause` | `1.0` | A pause this long (seconds) always starts a new subtitle. |
| `sentence_pause` | `3.0` | A pause this long (seconds) ends a sentence even without punctuation. |
| `max_sentence_words` | `60` | Safety cap: a sentence never gets longer than this many words. Not shown in the GUI. |
| `reading_speed_cps` | `0.0` | Reading speed in characters per second. `0` = per language (17 English, 15 Arabic, 9 Chinese...). |

## style

Style: look of burned-in and .ass subtitles. In the app: Subtitle Style tab.

| Field | Default | Description |
|---|---|---|
| `preset` | `"Classic"` | Preset name: `Classic`, `YouTube Box`, `Cinema`, `Bold Yellow` or `Shorts / Reels`. The other fields hold the actual values (a preset is a starting point). |
| `font` | `"Arial"` | Font family name (must be installed, unless `font_file` is set). |
| `font_file` | `""` | Path to a `.ttf`/`.otf` file to use for burning. GUI: Use font file… |
| `size_pct` | `5.2` | Font size as a percentage of the video height. |
| `bold` | `false` | Bold text. |
| `italic` | `false` | Italic text. |
| `primary_color` | `"#FFFFFF"` | Text colour, `#RRGGBB`. |
| `outline_color` | `"#000000"` | Outline colour. |
| `outline_width` | `2.5` | Outline width in pixels at 1080p (scaled to the video). |
| `shadow` | `1.0` | Shadow distance in pixels at 1080p. |
| `shadow_color` | `"#000000"` | Shadow colour. |
| `shadow_opacity` | `0.6` | Shadow opacity, 0-1. |
| `background` | `"none"` | `none` or `box`. |
| `box_color` | `"#000000"` | Box colour. |
| `box_opacity` | `0.65` | Box opacity, 0-1. |
| `box_padding` | `6.0` | Space around the text inside the box, pixels at 1080p. |
| `position` | `"bottom"` | `bottom`, `middle` or `top`. |
| `margin_v_pct` | `6.0` | Vertical margin, % of the video height. |
| `margin_h_pct` | `8.0` | Left and right margin, % of the video width. |
| `bilingual` | `false` | Burn the original language small above the translation. GUI: Bilingual (show original language small above the translation). |
| `secondary_size_pct` | `3.8` | Font size of the original-language line in bilingual mode, % of height. |
| `secondary_color` | `"#FFE680"` | Colour of the original-language line in bilingual mode. |

## output

Output: files and videos. In the app: Languages & Output tab; the encoder fields are under Video encoding on the Timing tab.

| Field | Default | Description |
|---|---|---|
| `output_dir` | `""` | Output folder. Empty = `<video folder>/<video name> - subtitles`. Otherwise each video gets a subfolder `<output_dir>/<video name>/`. GUI: Save to. CLI: `--out`. |
| `write_srt` | `true` | Write `.srt` files. CLI: `--no-srt` turns it off. |
| `write_vtt` | `false` | Also write `.vtt` files. CLI: `--vtt`. |
| `write_ass` | `false` | Also write styled `.ass` files. CLI: `--ass`. |
| `include_source` | `true` | Also produce subtitles in the original language. GUI: Include subtitles in the original language. |
| `burn` | `false` | Burn subtitles into the video (re-encodes). CLI: `--burn`. |
| `burn_languages` | `[]` | Languages to burn, one video each; `"src"` = the original language. GUI: Burn language. CLI: `--burn ar,src`. |
| `embed` | `false` | Make a video with selectable subtitle tracks (no re-encode). CLI: `--embed`. |
| `embed_container` | `"mkv"` | `mkv` or `mp4`. CLI: `--container`. |
| `video_encoder` | `"auto"` | `auto`, `libx264`, `h264_nvenc`, `hevc_nvenc`, `h264_videotoolbox`, `h264_qsv` or `h264_amf`. GUI: Encoder. |
| `quality_crf` | `18` | Quality, lower = better and bigger (x264 CRF; mapped to the hardware encoders' equivalent). GUI: Quality (CRF). |
| `encoder_preset` | `"medium"` | Encoder speed preset (`veryfast`, `fast`, `medium`, `slow`...). GUI: Preset. |
| `rtl_marks` | `true` | Add an invisible right-to-left mark (U+200F) to Arabic/Persian/Urdu/Hebrew lines so punctuation sits on the correct side. |
| `keep_work_files` | `true` | Keep the `.lisan/` cache (transcript, translation cache) so runs can resume. |

## review_transcript

| Field | Default | Description |
|---|---|---|
| `review_transcript` | `false` | Pause after transcription so you can edit the transcript (GUI only). GUI: Let me review and edit the transcript before translating. |

## Example: Shorts in Arabic and French

```json
{
  "transcription": {
    "model": "large-v3-turbo"
  },
  "translation": {
    "backend": "ollama",
    "model": "qwen3:8b",
    "target_languages": [
      "ar",
      "fr"
    ],
    "video_context": "Short cooking clips for Instagram and TikTok",
    "glossary": "air fryer = air fryer\nAbu Ahmed = أبو أحمد"
  },
  "segmentation": {
    "max_chars_per_line": 30,
    "max_lines": 1,
    "max_cue_duration": 4.0
  },
  "style": {
    "preset": "Shorts / Reels",
    "font": "Cairo",
    "bold": true,
    "size_pct": 4.5,
    "position": "middle"
  },
  "output": {
    "write_srt": false,
    "burn": true,
    "burn_languages": [
      "ar",
      "fr"
    ]
  }
}
```

## Full default preset

This is what **File > Save job preset...** writes with the default settings:

```json
{
  "transcription": {
    "model": "large-v3",
    "language": "auto",
    "device": "auto",
    "compute_type": "auto",
    "beam_size": 5,
    "vad": true,
    "vad_threshold": 0.35,
    "vad_min_silence_ms": 400,
    "vad_speech_pad_ms": 200,
    "names_and_terms": "",
    "audio_cleanup": true,
    "batched": false,
    "batch_size": 8,
    "punctuation": "auto",
    "punctuation_model": "1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase"
  },
  "translation": {
    "backend": "ollama",
    "model": "qwen3:8b",
    "base_url": "",
    "api_key": "",
    "quantization": "4bit",
    "target_languages": [],
    "video_context": "",
    "custom_instructions": "",
    "glossary": "",
    "refine": false,
    "batch_size": 8,
    "context_sentences": 4,
    "temperature": 0.1,
    "max_retries": 2,
    "request_timeout": 300
  },
  "segmentation": {
    "max_chars_per_line": 42,
    "max_lines": 2,
    "max_cue_duration": 7.0,
    "min_cue_duration": 1.0,
    "min_gap": 0.084,
    "lead_in": 0.05,
    "linger": 0.35,
    "close_gap": 0.6,
    "chunk_pause": 1.0,
    "sentence_pause": 3.0,
    "max_sentence_words": 60,
    "reading_speed_cps": 0.0
  },
  "style": {
    "preset": "Classic",
    "font": "Arial",
    "font_file": "",
    "size_pct": 5.2,
    "bold": false,
    "italic": false,
    "primary_color": "#FFFFFF",
    "outline_color": "#000000",
    "outline_width": 2.5,
    "shadow": 1.0,
    "shadow_color": "#000000",
    "shadow_opacity": 0.6,
    "background": "none",
    "box_color": "#000000",
    "box_opacity": 0.65,
    "box_padding": 6.0,
    "position": "bottom",
    "margin_v_pct": 6.0,
    "margin_h_pct": 8.0,
    "bilingual": false,
    "secondary_size_pct": 3.8,
    "secondary_color": "#FFE680"
  },
  "output": {
    "output_dir": "",
    "write_srt": true,
    "write_vtt": false,
    "write_ass": false,
    "include_source": true,
    "burn": false,
    "burn_languages": [],
    "embed": false,
    "embed_container": "mkv",
    "video_encoder": "auto",
    "quality_crf": 18,
    "encoder_preset": "medium",
    "rtl_marks": true,
    "keep_work_files": true
  },
  "review_transcript": false
}
```

Developers: the dataclasses are in [`lisan/config.py`](../lisan/config.py). When you add a field,
give it a default (old presets must keep loading) and regenerate this page.
