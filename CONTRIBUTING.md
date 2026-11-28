# Contributing to Lisan

Thank you for helping! Lisan is for creators first, so contributions that make it easier, more
reliable or better at more languages are the most valuable. You do not need to write code to
help: bug reports with logs, documentation fixes and translations of the docs are very welcome.

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting bugs and asking for features

- **Bugs:** use the *Bug report* template. Include the output of **Check system** (or
  `lisan-cli --check`) and the `job.log` from `<output folder>/.lisan/`. See
  [Where the logs are](docs/TROUBLESHOOTING.md#where-the-logs-are).
- **Features:** use the *Feature request* template and describe the problem you want solved
  (for example "my Shorts need one-line subtitles") rather than only the solution.
- **Security problems:** please do not open a public issue; see [SECURITY.md](SECURITY.md).

## Development setup

You need Python 3.10-3.12, git and ffmpeg.

```bash
git clone https://github.com/Nasser-Obeid/Lisan.git
cd Lisan
# Easiest: the normal installer (creates .venv, installs everything, registers lisan-cli)
./install.sh            # Windows: install.bat

# Then add the development tools
.venv/bin/python -m pip install -r requirements-dev.txt      # Windows: .venv\Scripts\python ...
```

Manual setup, if you prefer:

```bash
python3.12 -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
pip install -e . --no-deps                # registers the lisan and lisan-cli commands
# Optional, for the Transformers and NLLB engines (install torch first, see requirements-full.txt):
pip install -r requirements-full.txt
```

Run the app with `python -m lisan`, the CLI with `python -m lisan cli --help`.

## Running the tests

```bash
python -m pytest            # all tests
python -m pytest -q -k timing     # only tests whose name contains "timing"
```

The tests cover the pure-Python logic (segmentation, timing, line breaking, alignment, writers,
styles, config) and need only `numpy`, `requests` and `pytest`. Tests that need a package that is
not installed (PySide6, faster-whisper, torch, ...) or ffmpeg **skip themselves** (use
`pytest.importorskip("faster_whisper")` or a `skipif` on `shutil.which("ffmpeg")`). No test may
download a model or need a GPU. CI runs the tests on Windows, macOS and Linux with Python 3.10
and 3.12 (`.github/workflows/tests.yml`).

## Code style

- Format and lint with [ruff](https://docs.astral.sh/ruff/) (settings in `pyproject.toml`):

  ```bash
  ruff check .
  ruff format .
  ```

- Type hints on public functions, `from __future__ import annotations` at the top of modules.
- User-facing text (GUI labels, errors, log messages) is plain English for non-technical
  creators: say what happened and what to do, not just the exception.

## Code layout

The full map, the cross-module contracts and the algorithms are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). In short:

```
lisan/            config, models, languages, catalog, progress, cli
lisan/core/       audio, transcription, punctuation, segmentation, timing, writers, video, pipeline
lisan/translate/  translation backends (Ollama, OpenAI-compatible, Transformers, NLLB) + shared LLM protocol
lisan/gui/        PySide6 window, tabs and widgets
scripts/          the Windows installer (install.ps1)
tests/            pytest suite
```

## Golden rules

These keep Lisan stable on 12 GB (and smaller) graphics cards. Please do not break them:

1. **No heavy imports in the GUI process.** The GUI never imports `torch`, `transformers`,
   `faster_whisper` or `ctranslate2`, not even indirectly. Anything that loads a model runs in a
   spawned worker process (`lisan/core/worker.py`), which frees all its VRAM when it exits.
2. **Heavy imports go inside functions**, never at module top level, in every module under
   `lisan/core/` and `lisan/translate/`.
3. **One model in memory at a time.** Stages run one after another, each in its own process.
4. **Every stage saves its result** in `<output>/.lisan/`, so a crash or cancel never loses work.
5. **Pure logic stays pure and tested.** `segment`, `timing`, `linebreak`, `align`, `writers`,
   `style` and the alignment part of `punctuate` have no heavy imports and must have unit tests.
6. **Config changes are backwards compatible.** Every new field in `lisan/config.py` needs a
   default; old presets must keep loading. Regenerate the tables in
   [docs/CONFIGURATION.md](docs/CONFIGURATION.md) when you change it.
7. **Windows 5.1-compatible installer.** `scripts/install.ps1` must run on Windows PowerShell 5.1
   (no `??`, no ternary, no `&&` chaining) and stay pure ASCII. `.bat`/`.ps1` files use CRLF line
   endings, `.sh`/`.command` files use LF (enforced by `.gitattributes`).

## Adding a translation backend

1. Create `lisan/translate/<name>.py`.
   - **An LLM** (anything that takes a prompt and returns text): subclass `protocol.LLMTranslator`
     and implement `complete(system: str, user: str, max_tokens: int) -> str` plus `load()` /
     `unload()`. Batching, prompting, JSON parsing, validation, retries and fallbacks are inherited.
   - **A dedicated MT model** (like NLLB): subclass `base.Translator` and implement `translate()`.
     Translate whole sentences and split them with `core.align.split_translation` so the result has
     exactly one string per source chunk.
   - Set `needs_subprocess = True` if it loads a model locally (it then runs in a worker process).
   - Import heavy libraries inside `load()`, never at the top of the module.
2. Register it in `get_translator()` and `BACKENDS` in `lisan/translate/__init__.py`, add its id to
   `TRANSLATION_BACKENDS` in `lisan/config.py`, add an entry to `TRANSLATION_ENGINES` in
   `lisan/catalog.py` (label, description, default model, suggested models), and add it to the
   `--translator` choices in `lisan/cli.py`.
3. Add tests with a fake `complete()` (no network, no model), and document it in
   [docs/MODELS.md](docs/MODELS.md), [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/CLI.md](docs/CLI.md),
   including its licence and cost.

## Adding or improving a language

Languages live in `lisan/languages.py`. Each entry has:

| Field | Meaning |
|---|---|
| `code` | ISO 639-1 code as Whisper uses it |
| `name`, `native` | English name and the name in the language itself (shown in the picker) |
| `nllb` | FLORES-200 code for NLLB-200 (for example `arb_Arab`) |
| `iso639_2` | 3-letter code written into MKV/MP4 track metadata |
| `rtl` | right-to-left script (adds RTL marks, right-aligned handling) |
| `no_spaces` | written without spaces between words (lines break by character) |
| `cps` | comfortable reading speed in characters per second |
| `line_chars` | default maximum characters per line |
| `prompt_note` | extra guidance for LLM translators (script, formality, digits...) |

Native speakers can help most by checking `cps`, `line_chars` and `prompt_note`, and by adding
the language's conjunctions and function words to the segmentation word lists in
`lisan/core/segment.py`, so subtitles split at natural places when that language is the *spoken*
language. Add a test with a real sentence.

## Documentation

Docs are Markdown, written for non-technical creators first (developer sections clearly marked).
Use the GUI labels exactly as they appear in the app. Keep relative links working; check them
before opening a pull request. Translations of the Quick start (like
[QUICKSTART.ar.md](QUICKSTART.ar.md)) are welcome: name them `QUICKSTART.<code>.md` and link them
from the README.

## Pull requests

- One topic per pull request; describe what changed and why, and how you tested it.
- `ruff check .` and `python -m pytest` pass.
- Update [CHANGELOG.md](CHANGELOG.md) under "Unreleased" for user-visible changes.
- By contributing you agree that your contribution is licensed under the [MIT licence](LICENSE).
