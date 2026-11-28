## What does this change?

<!-- A short description. Link the issue it fixes: "Fixes #123". -->

## Why?

## How was it tested?

<!-- Tests added or run, operating system(s), GPU or CPU, sample video used. -->

## Checklist

- [ ] `ruff check .` passes
- [ ] `python -m pytest` passes (new logic has tests; tests that need optional packages skip themselves)
- [ ] No heavy imports (torch, transformers, faster_whisper, ctranslate2) in the GUI process or at module top level
- [ ] New config fields have defaults (old presets still load) and `docs/CONFIGURATION.md` is updated
- [ ] User-facing docs updated (README / docs/) and CHANGELOG.md has an entry under "Unreleased"
- [ ] `.bat`/`.ps1` files keep CRLF line endings and stay Windows PowerShell 5.1 compatible
