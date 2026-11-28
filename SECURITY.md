# Security

## Your data

- **Audio and video never leave your computer.** Transcription, punctuation and local translation
  (Ollama, Transformers, NLLB) run locally.
- **Cloud translation sends text only.** With the Cloud API engine, the transcript text (plus the
  video description, glossary and instructions you entered) is sent to the provider you chose,
  under that provider's privacy terms.
- **API keys are stored in plain text** in your local settings file, `settings.json` in the settings
  folder (Windows `%APPDATA%\lisan`, macOS `~/Library/Application Support/lisan`, Linux
  `~/.config/lisan`). Anyone with access to your user account can read it. If you prefer, leave the
  key field empty and set the `OPENAI_API_KEY` environment variable instead.
- **Job presets can contain your API key** if you entered one. Remove `"api_key"` before sharing a
  preset file.
- Logs (`.lisan/job.log`, `crash.log`) can contain file names and transcript text. Check them before
  posting them publicly.
- Models are downloaded from Hugging Face and Ollama. Lisan prefers `safetensors` weights, which
  cannot run code when loaded.

## Supported versions

Security fixes are made for the latest release.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Instead, use GitHub's private
reporting: on <https://github.com/Nasser-Obeid/Lisan>, open the **Security** tab and click
**Report a vulnerability**. Include what you found, how to reproduce it, and what an attacker could
do with it. We aim to reply within a week and will credit you in the release notes if you wish.
