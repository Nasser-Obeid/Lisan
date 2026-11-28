<!-- Replace docs/images/screenshot.png with a real screenshot of the main window. -->

<p align="center">
  <img src="assets/lisan_256.png" alt="Lisan logo" width="128">
</p>

<h1 align="center">Lisan</h1>

<p align="center">
  <b>Subtitles for your videos in any language. Accurate timing, private, and it runs on your own computer.</b>
</p>

<p align="center">
  <!-- Optional badges: they start working once the repository is on GitHub. -->
  <a href="https://github.com/Nasser-Obeid/Lisan/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/Nasser-Obeid/Lisan/actions/workflows/tests.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-blue.svg"></a>
  <img alt="Windows | macOS | Linux" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg">
</p>

<p align="center">
  <a href="QUICKSTART.md">Quick start</a> ·
  <a href="QUICKSTART.ar.md">دليل البدء السريع بالعربية</a> ·
  <a href="docs/USER_GUIDE.md">User guide</a> ·
  <a href="docs/TROUBLESHOOTING.md">Troubleshooting</a>
</p>

---

Lisan ("tongue" or "language" in Arabic) is a free, open-source desktop app for content creators.
Drag a video in and Lisan:

1. **writes down what is said** with Whisper, the best open speech recognition model,
2. **fixes missing punctuation**, so sentences start and end where they really do,
3. **translates the subtitles into as many languages as you want**, with AI running on your
   own graphics card (through Ollama or Hugging Face) or with a cloud service you choose,
4. **gives you exactly what you need**: `.srt` files for YouTube, Premiere or DaVinci Resolve,
   a video with the subtitles burned in for Shorts, Reels and TikTok, and/or a video with
   subtitle tracks viewers can switch on and off.

Your audio never leaves your computer. If you choose a cloud translator, only the text is sent.

<p align="center">
  <img src="docs/images/screenshot.png" alt="Lisan main window" width="800">
</p>

> **Screenshot placeholder.** `docs/images/screenshot.png` is a stand-in image. Replace it with
> a real screenshot of the main window (about 1600 x 1000 pixels) before publishing.

## Features

- **Drag and drop** videos, audio files or whole folders; process a whole queue in one go.
- **Speech to text in about 100 languages** with faster-whisper (Large v3, Large v3 Turbo and smaller models),
  with automatic language detection.
- **Punctuation restoration** in 47 languages, so even rambling speech becomes proper sentences.
- **Translation into any number of languages at once** (Arabic, French, Spanish, Hindi, Chinese, ... 80 in the list):
  - **Ollama** (local, recommended): free, private, runs Qwen3, Gemma 3, Aya and more on your GPU.
  - **Local model (Hugging Face Transformers)**: any chat model, loaded in 4-bit.
  - **Cloud API (OpenAI-compatible)**: OpenAI, Google Gemini, OpenRouter, DeepSeek, Groq, Mistral, LM Studio...
  - **NLLB-200**: Meta's fast, light translation model (200 languages, non-commercial licence).
- **Better translations**: tell Lisan what the video is about, give it a glossary
  (`source term = translation`), extra instructions, and an optional proofreading pass.
- **Review and edit the transcript** before translating, so a misheard name is fixed once,
  in every language.
- **Outputs**: `.srt`, `.vtt`, `.ass`, burned-in videos (one per language), and MKV/MP4 files with
  selectable subtitle tracks. Bilingual subtitles (original small above the translation) are optional.
- **Subtitle styles** with a **live preview on a frame of your own video**: presets (Classic,
  YouTube Box, Cinema, Bold Yellow, Shorts / Reels), any font, colours, outline, box, shadow, position.
- **Proper right-to-left support** for Arabic, Persian, Urdu and Hebrew.
- **Hardware video encoding** (NVIDIA NVENC, Apple VideoToolbox, Intel QSV, AMD AMF) with automatic fallback to the CPU.
- **Built for 12 GB graphics cards and smaller**: one model in memory at a time, automatic fallbacks
  when memory runs out, nothing lost if something crashes.
- **Resume**: finished work is cached, so running a video again skips what is already done.
- **Command line** for batch work and automation, with the same settings as the app.
- Windows, macOS and Linux. MIT licence.

## How it fixes choppy subtitles

Auto-captions often look like this, because speech recognition loses the punctuation on fast or
overlapping speech and the subtitles get cut in random places:

```
what time when did you uh move in with your mom again oh
wow um how long goes that when
```

The translation is then cut the same way, so one Arabic subtitle can end one sentence and start
the next. Lisan first **restores the sentences**, then **splits them at natural places** (commas,
pauses, "and", "but"...), and then **translates whole sentences while keeping every piece in sync
with the speech**:

```
What time... when did you, uh,
move in with your mom again?

Oh, wow.
```

Read the full story in [How Lisan works](docs/HOW_IT_WORKS.md).

## Install

Download the code (green **Code** button > **Download ZIP**, then extract it; or `git clone`).
The installer asks one question (Full or Light) and does everything else.
See the [Quick start](QUICKSTART.md) for screenshots-in-words of every step.

**Windows 10/11**

```
1. Extract the ZIP to a simple folder, for example C:\Lisan
2. Double-click install.bat and answer the question
3. Start Lisan with the "Lisan" shortcut on your Desktop (or run.bat)
```

**macOS (Apple Silicon recommended)**

```
1. Install Homebrew from https://brew.sh if you do not have it
2. Double-click install.command (first time: right-click > Open) and answer the question
3. Start Lisan by double-clicking run.command
```

**Linux (Ubuntu, Debian, Fedora, Arch, openSUSE)**

```
1. cd Lisan
2. ./install.sh
3. Start "Lisan" from your applications menu (or ./run.sh)
```

**Full or Light?** Choose **Full** if you have an NVIDIA graphics card and want every local
translation engine (it installs PyTorch, about 4-5 GB). Choose **Light** for transcription plus
translation through Ollama or a cloud API (much smaller download). You can switch later by running
the installer again. To update, run `update.bat` (Windows) or `./update.sh` (macOS/Linux).

## Your first video in 2 minutes

Open Lisan, drag a video into **Videos**, tick the languages under **Translate to**, choose what
you want under **What do you want to get?**, and press **▶ Start**. The step-by-step version is in
the [Quick start](QUICKSTART.md).

## What will run on my computer?

The models load one at a time, so you need enough graphics memory (VRAM) for the biggest single
model, not for all of them together.

| Your hardware | Transcription model | Local translation (Ollama) | Notes |
|---|---|---|---|
| **CPU only** (no NVIDIA GPU) | Large v3 Turbo, Small or Medium | `qwen3:4b` (slow) or a cloud API | Works, but slowly. A cloud translator is the fastest choice. |
| **4 GB VRAM** (GTX 1650, RTX 3050 laptop) | Large v3 Turbo | `qwen3:4b`, `gemma3:4b` | NLLB-200 600M is also an option. |
| **6 GB VRAM** (RTX 2060, 3060 laptop) | Large v3 | `qwen3:4b`, or `qwen3:8b` (partly on the CPU) | |
| **8 GB VRAM** (RTX 3060 Ti, 3070, 4060) | Large v3 | `qwen3:8b` | Transformers: Qwen3 8B in 4-bit (~6 GB). |
| **12 GB VRAM** (RTX 3060 12 GB, 4070) | Large v3 | `qwen3:8b` (fast) or `qwen3:14b` / `gemma3:12b` (better) | Transformers Qwen3 14B 4-bit (~10.5 GB) is tight: close other GPU apps. |
| **16 GB+ VRAM** (RTX 4080, 4090, 5080, 5090) | Large v3 | `qwen3:14b`, `gemma3:12b` | Everything fits comfortably. |
| **Apple Silicon** (M1-M4) | Large v3 Turbo (runs on the CPU) | 16 GB RAM: `qwen3:8b`; 32 GB+: `qwen3:14b` | Ollama uses the Apple GPU. |

More detail, speeds and costs: [Choosing models](docs/MODELS.md).

## Documentation

| For everyone | For power users and developers |
|---|---|
| [Quick start](QUICKSTART.md) · [بالعربية](QUICKSTART.ar.md) | [Command line (CLI)](docs/CLI.md) |
| [User guide: every option explained](docs/USER_GUIDE.md) | [Job preset / configuration reference](docs/CONFIGURATION.md) |
| [Choosing models](docs/MODELS.md) | [Architecture](docs/ARCHITECTURE.md) |
| [How Lisan works](docs/HOW_IT_WORKS.md) | [Contributing](CONTRIBUTING.md) |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | [Changelog](CHANGELOG.md) · [Security](SECURITY.md) |

Coming from the original `add_arabic_subs.py` script? See
[Coming from add_arabic_subs.py](docs/USER_GUIDE.md#coming-from-add_arabic_subspy).

## Command line

Everything the app does is also available from a terminal:

```bash
# English video -> English + Arabic + French subtitles, and an Arabic burned-in copy
lisan-cli "My Video.mp4" --to ar,fr --burn ar

# A whole folder, transcription only
lisan-cli ~/Videos/*.mp4 --translator none
```

All flags and examples: [docs/CLI.md](docs/CLI.md).

## FAQ

**Is it free?** Yes. Lisan is free and open source (MIT). Local models are free too. Cloud
translators charge per use (typically a few cents per hour of video per language with the
"mini"/"flash" models).

**Does it need the internet?** Only to install and to download each model once. After that,
transcription and local translation work offline.

**Is my video uploaded anywhere?** No. Audio and video stay on your computer. With a cloud
translator, only the subtitle text is sent to the provider you chose.

**I do not have an NVIDIA graphics card.** Lisan still works on the CPU (slower) and on Apple
Silicon Macs. Pick a smaller transcription model and Ollama or a cloud translator.

**Can I fix mistakes?** Yes: tick "Let me review and edit the transcript before translating",
or edit the `.srt` files and burn them again with **Tools > Burn an existing .srt into a video...**

**Can I use it for commercial videos?** Lisan itself, Whisper and Qwen3 allow commercial use.
NLLB-200 and Aya are **non-commercial only**. See the licence notes in [MODELS.md](docs/MODELS.md#licences).

**How do I uninstall it?** Delete the Lisan folder and the Desktop shortcut. Models are stored
separately; see [Uninstalling](docs/USER_GUIDE.md#uninstalling).

More answers: [Troubleshooting](docs/TROUBLESHOOTING.md).

## Contributing

Bug reports, translations of the docs, new translation backends and fixes are all welcome.
Start with [CONTRIBUTING.md](CONTRIBUTING.md). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
To report a security problem, see [SECURITY.md](SECURITY.md).

## Licence

Lisan is released under the [MIT licence](LICENSE). The AI models it downloads have their own
licences; see [docs/MODELS.md](docs/MODELS.md#licences).

Lisan is built on [faster-whisper](https://github.com/SYSTRAN/faster-whisper),
[CTranslate2](https://github.com/OpenNMT/CTranslate2), [punctuators](https://pypi.org/project/punctuators/),
[Ollama](https://ollama.com), [Hugging Face Transformers](https://github.com/huggingface/transformers),
[FFmpeg](https://ffmpeg.org) and [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/).
