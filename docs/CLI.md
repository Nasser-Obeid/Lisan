# Command line (CLI)

Everything the Lisan window does is also available from a terminal: handy for batches, scripts,
servers without a screen, and automation. The CLI uses exactly the same settings as the app
(see [CONFIGURATION.md](CONFIGURATION.md)) and the same output folders and cache.

## Running it

The installer creates the `lisan-cli` command inside Lisan's private environment:

| | Windows (`cmd` or PowerShell, in the Lisan folder) | macOS / Linux (in the Lisan folder) |
|---|---|---|
| Directly | `.venv\Scripts\lisan-cli "My Video.mp4" --to ar` | `.venv/bin/lisan-cli "My Video.mp4" --to ar` |
| Through Python | `.venv\Scripts\python -m lisan cli "My Video.mp4" --to ar` | `./run.sh cli "My Video.mp4" --to ar` |
| After activating the environment | `.venv\Scripts\activate`, then `lisan-cli ...` | `source .venv/bin/activate`, then `lisan-cli ...` |

`python -m lisan` with no arguments opens the window; `python -m lisan cli ...` runs the CLI.
The examples below write just `lisan-cli`.

```
lisan-cli VIDEO [VIDEO ...] [options]
```

Settings are combined in this order (later wins): built-in defaults, then a job preset given with
`--config`, then the flags on the command line.

## All options

### Languages

| Flag | Default | Meaning |
|---|---|---|
| `--to LANGS` | none | Target languages, comma-separated codes: `--to ar,fr,es`. Without it you get the original language only. Codes are listed in [`lisan/languages.py`](../lisan/languages.py) (for example `ar`, `fr`, `es`, `de`, `hi`, `zh`, `zh-TW`, `ja`, `ko`, `tr`, `fa`, `ur`). |
| `--from LANG` | `auto` | Spoken language (`en`, `ar`, ...) or `auto` to detect it. |

### Transcription

| Flag | Default | Meaning |
|---|---|---|
| `--whisper MODEL` | `large-v3` | Whisper model: `large-v3`, `large-v3-turbo`, `distil-large-v3` (English only), `medium`, `small`, `base`, `tiny`, a Hugging Face repo id or a local folder. |
| `--device auto\|cuda\|cpu` | `auto` | Where to run Whisper. |
| `--terms TEXT` | none | Names and terms that appear in the video, to help spelling: `--terms "Ahmed, DaVinci Resolve, LUT"`. |
| `--punctuation auto\|always\|off` | `auto` | Punctuation restoration (see [How Lisan works](HOW_IT_WORKS.md)). |

### Translation

| Flag | Default | Meaning |
|---|---|---|
| `--translator ollama\|openai\|transformers\|nllb\|none` | `ollama` | Translation engine. `openai` means any OpenAI-compatible API. `none` = no translation. |
| `--model NAME` | per engine (`qwen3:8b` for Ollama) | Model for the engine: `qwen3:14b`, `gpt-4.1-mini`, `Qwen/Qwen3-14B`, `facebook/nllb-200-distilled-600M`... |
| `--base-url URL` | per engine | Server address: Ollama `http://localhost:11434`; OpenAI-compatible, for example `https://api.openai.com/v1`, `https://openrouter.ai/api/v1`, `http://localhost:1234/v1` (LM Studio). |
| `--api-key KEY` | env `OPENAI_API_KEY` | API key for `--translator openai`. Prefer the environment variable, so the key does not end up in your shell history. |
| `--context TEXT` | none | What the video is about; the most useful hint for good translations. |
| `--glossary FILE` | none | Text file (UTF-8) with one `source term = translation` per line. |
| `--instructions TEXT` | none | Extra rules for the translator, in plain words. |
| `--refine` | off | Proofreading pass (slower, higher quality). |

### Outputs

| Flag | Default | Meaning |
|---|---|---|
| `--no-srt` | SRT on | Do not write `.srt` files. |
| `--vtt` | off | Also write `.vtt` files. |
| `--ass` | off | Also write styled `.ass` files. |
| `--burn LANGS` | off | Burn subtitles into the video, one video per language: `--burn ar,fr`. Use `src` for the original language: `--burn src,ar`. |
| `--embed` | off | Make a video with all languages as selectable subtitle tracks (no re-encoding). |
| `--container mkv\|mp4` | `mkv` | Container for `--embed`. |
| `--out DIR` | next to each video | Output folder. Each video gets its own subfolder inside it (`DIR/My Video/`). Without `--out`: `<video folder>/<video name> - subtitles/`. |

Styles, timing and video encoding have no individual flags: set them in a job preset (save one
from the app with **File > Save job preset...**, or see [CONFIGURATION.md](CONFIGURATION.md)) and
pass it with `--config`.

### Settings files

| Flag | Meaning |
|---|---|
| `--config FILE` | Load a job preset (`.json`, the same format as **File > Save job preset...**). Flags on the command line override it. |
| `--save-config FILE` | Write the combined settings (preset + flags) to `FILE`, to reuse with `--config` or to load in the app. |

### Workflow

| Flag | Meaning |
|---|---|
| `--transcribe-only` | Stop after transcription and punctuation. Writes the editable transcript `<output folder>/<video name>.<lang>.txt` (one `start --> end \| text` line per sentence) and the original-language subtitles. The full transcript is also kept in `<output folder>/.lisan/transcript.json`. |
| `--from-transcript FILE` | Skip transcription and use this transcript: the edited `.txt` written by `--transcribe-only`, or an edited `.lisan/transcript.json` (change the `"text"` of a sentence; its word timings are re-aligned automatically). |
| `--from-srt FILE` | Skip all AI steps and burn this existing (for example hand-edited) `.srt` into the video, using the style from your settings. |
| `--no-cache` | Ignore the `.lisan` cache and redo everything (transcription and translations). |

### Information

| Flag | Meaning |
|---|---|
| `--list-models` | Show the suggested transcription models and translation engines and models, with their memory needs. |
| `--check` | System check: GPU and free VRAM, CUDA libraries, ffmpeg, Ollama, installed packages. The same as the **Check system** button. |
| `-h`, `--help` | Show the built-in help with every option. |

---

## Examples

### 1. One video, three languages, Arabic burned in

```bash
lisan-cli "My Video.mp4" --to ar,fr,es --burn ar
```

Result in `My Video - subtitles/`: `My Video.en.srt`, `.ar.srt`, `.fr.srt`, `.es.srt` and
`My Video.ar.burned.mp4`.

### 2. A whole folder (batch)

```bash
# macOS / Linux
lisan-cli ~/Videos/Episodes/*.mp4 --to ar --context "Weekly tech review show"
```

```powershell
# Windows PowerShell
lisan-cli (Get-ChildItem "D:\Videos\Episodes\*.mp4").FullName --to ar
```

```bat
:: Windows cmd (one video after another)
for %f in ("D:\Videos\Episodes\*.mp4") do lisan-cli "%f" --to ar
```

Videos that were already processed are skipped quickly thanks to the cache, so you can run the
same command again after adding new episodes.

### 3. Transcribe only, edit, then translate

```bash
# 1) Transcribe and stop
lisan-cli "Interview.mp4" --from en --terms "Dr. Layla Haddad, Amman" --transcribe-only

# 2) Open "Interview - subtitles/Interview.en.txt" in a text editor and correct the text after
#    the "|" on the lines that are wrong. Keep the times as they are. Delete the text of a line
#    to remove it. (The review dialog in the app is the friendlier way to do this step.)

# 3) Translate from the corrected transcript
lisan-cli "Interview.mp4" --from-transcript "Interview - subtitles/Interview.en.txt" --to ar,fr
```

### 4. Burn an edited SRT

```bash
# Fix the Arabic subtitles in any editor, then:
lisan-cli "My Video.mp4" --from-srt "My Video - subtitles/My Video.ar.srt" --config shorts.json
```

`--config` is optional; it applies the style (font, size, position) saved in that preset.

### 5. Cloud API with the key in an environment variable

```bash
# macOS / Linux
export OPENAI_API_KEY="sk-..."
lisan-cli talk.mp4 --to de,ja --translator openai --model gpt-4.1-mini
```

```bat
:: Windows cmd
set OPENAI_API_KEY=sk-...
lisan-cli talk.mp4 --to de,ja --translator openai --model gpt-4.1-mini
```

Other providers use the same engine with their own address. The `OPENAI_API_KEY` variable is used
for any of them when `--api-key` is not given:

```bash
export OPENAI_API_KEY="$GEMINI_API_KEY"
lisan-cli talk.mp4 --to ar --translator openai \
  --base-url https://generativelanguage.googleapis.com/v1beta/openai/ --model gemini-2.5-flash
```

### 6. Local Ollama model, best quality, with glossary and proofreading

```bash
ollama pull qwen3:14b
lisan-cli lecture.mp4 --to ar --translator ollama --model qwen3:14b \
  --context "University lecture on organic chemistry for first-year students" \
  --glossary chem-terms.txt --refine
```

`chem-terms.txt`:

```
alkene = ألكين
functional group = مجموعة وظيفية
```

### 7. Save settings once, reuse them for every Short

```bash
# Make one Short with all the settings you want, and save them
lisan-cli short1.mp4 --to ar,fr --burn ar,fr --no-srt --whisper large-v3-turbo --save-config shorts.json

# Reuse them (style and timing can be edited in shorts.json or saved from the app)
lisan-cli short2.mp4 short3.mp4 --config shorts.json
```

### 8. Original language only, as SRT + VTT, into one folder

```bash
lisan-cli podcast-ep*.mp3 --translator none --vtt --out ~/Podcast/subtitles
```

### 9. A video with selectable tracks (MP4), on the CPU

```bash
lisan-cli trip.mov --to ar,en,fr --embed --container mp4 --device cpu --whisper large-v3-turbo
```

### 10. NLLB-200 (fast, non-commercial use only)

```bash
lisan-cli clip.mp4 --to sw,yo,ha --translator nllb --model facebook/nllb-200-distilled-1.3B
```

### 11. Check the system and list models

```bash
lisan-cli --check
lisan-cli --list-models
```

## Exit codes and logs

The CLI prints progress to the terminal and writes the same detailed log as the app to
`<output folder>/.lisan/job.log`. A non-zero exit code means at least one video failed; the
message says which one and why (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)).
