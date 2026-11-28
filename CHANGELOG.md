# Changelog

All notable changes to Lisan are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- **macOS: burning subtitles failed.** Since January 2026 Homebrew's regular `ffmpeg` no longer
  includes libass. The installer now installs `ffmpeg-full`, Lisan finds it automatically, and if
  an ffmpeg without libass is used, burning stops with a clear message explaining the fix.
- **Windows: Cancel could hang during burning or audio extraction** when ffmpeg was installed as a
  launcher (for example by Chocolatey): only the launcher was stopped, not the real ffmpeg. Lisan
  now stops the whole process tree.
- **CI:** macOS uses `ffmpeg-full`; failing tests are posted as annotations that are readable
  without signing in to GitHub; updated GitHub Actions versions.

## [1.0.0] - Initial release

The first public release. Lisan grew out of a single script, `add_arabic_subs.py`
(English video to Arabic subtitles with Qwen3 14B); 1.0.0 turns it into a desktop app for any
language pair.

### Added

- **Desktop app** (PySide6) for Windows, macOS and Linux: drag-and-drop queue of videos, audio files
  and folders; tabs for Languages & Output, Models, Subtitle Style, Timing and Log; progress bar with
  stage label, Cancel, and Check system.
- **One-step installers**: `install.bat` (Windows), `install.command` (macOS), `install.sh` (Linux)
  with a Full (PyTorch) or Light choice, optional Ollama and `qwen3:8b`, ffmpeg setup, a Desktop
  shortcut / app menu entry, and a closing system check. Plus `run`, `run_debug` and `update` scripts.
- **Transcription in about 100 languages** with faster-whisper (Large v3, Large v3 Turbo, Distil,
  Medium, Small, Base, Tiny), automatic language detection, names & terms hints, optional batched
  "Fast mode", and an automatic device and precision choice with fallback (float16, int8_float16,
  int8, CPU).
- **Punctuation restoration** (47 languages, CPU-only ONNX model) in Auto, Always or Off mode, aligned
  back onto the original word timings.
- **Translation into any number of languages at once** with Ollama, Hugging Face Transformers (4-bit),
  any OpenAI-compatible API (OpenAI, Gemini, OpenRouter, DeepSeek, Groq, Mistral, LM Studio, custom)
  or NLLB-200; video description, glossary, extra instructions, optional proofreading pass, and
  per-language rules (for example Modern Standard Arabic without diacritics, Western digits).
- **Transcript review dialog** to fix the transcript before it is translated.
- **Outputs**: SRT, VTT, ASS; burned-in videos (one per language, including the original language);
  MKV or MP4 with selectable subtitle tracks (no re-encode, language-tagged); bilingual subtitles.
- **Subtitle styles** with presets (Classic, YouTube Box, Cinema, Bold Yellow, Shorts / Reels), any
  font or font file, resolution-independent sizes, colours, outline, shadow, box, position, and a
  live preview on a frame of the selected video.
- **Hardware video encoding** (NVENC, VideoToolbox, QSV, AMF) with automatic fallback to x264.
- **Resume**: transcript and translation cache in `.lisan/`, saved after every batch.
- **Job presets** (JSON) shared by the app and the CLI.
- **Command line** `lisan-cli` with every option, batch processing, `--transcribe-only`,
  `--from-transcript`, `--from-srt`, `--check` and `--list-models`.
- **Documentation** for creators (Quick start in English and Arabic, User guide, Models,
  How it works, Troubleshooting) and developers (CLI, Configuration, Architecture, Contributing).

### Fixed (compared with `add_arabic_subs.py`)

- **Choppy, badly split subtitles.** The script split sentences only at punctuation, 1.2 s pauses or
  45 words, so unpunctuated speech was cut in random places ("...with your mom again oh" / "wow um
  how long goes that when"). Lisan restores punctuation first and plans each cue with a cost model
  (punctuation, pauses, conjunctions, no splits after articles or prepositions, length and duration
  limits).
- **Arabic cues that mixed two sentences.** The script translated fragments and then cut the Arabic
  by character proportion, unrelated to when the words were spoken. Lisan translates whole sentences
  chunk by chunk, so each translated cue keeps the timing of the speech it translates, with
  validation and fallbacks.
- **Timing**: lead-in (0.05 s), linger 0.35 s (was 0.15 s), minimum and maximum duration (1-7 s,
  was 6 s maximum), per-language reading speed (Arabic 15 cps, was 17), closing of short gaps
  (< 0.6 s) to avoid flicker, and cleanup of Whisper timestamp glitches.
- **GPU memory**: the script kept the translation model in the main process and required a CUDA GPU
  with float16. Lisan runs every model in its own process, one at a time, checks free VRAM, retries
  automatically on out-of-memory, and works on the CPU and Apple Silicon.
- **English to Arabic only**: any spoken language, any number of target languages.
- **Transformers only**: Ollama (default), cloud APIs and NLLB-200 as well; Light install without PyTorch.
- **Lost work on crashes**: every stage is cached and resumable.
- **Cancel responsiveness**: Cancel stops an Ollama or cloud API request within a fraction of a
  second instead of waiting for the request timeout.
- **Fixed burned-in look and CPU-only encoding**: configurable styles, presets and hardware encoders.
- **Text-file editing round trip** (`.en.txt` + `--from-en`): replaced by the review dialog and an
  editable JSON transcript that keeps word timings.
