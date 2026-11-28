# Choosing models

Lisan uses up to three AI models per video, **one at a time**:

1. a **transcription** model (Whisper, through faster-whisper) that turns speech into text,
2. a small **punctuation** model that repairs missing punctuation (runs on the CPU, no graphics memory),
3. a **translation** model (Ollama, Hugging Face Transformers, a cloud API, or NLLB-200).

Because only one model is loaded at a time, you need enough graphics memory (VRAM) for the
**largest single model**, not for all of them together. Every model field in Lisan is editable:
the lists are suggestions, and you can type any other model name.

**Contents:** [Transcription](#transcription-models) · [Translation](#translation-models) ·
[By VRAM](#recommendations-by-graphics-memory) · [RTX 3060 12 GB](#recommended-setup-for-an-rtx-3060-12-gb) ·
[Cloud providers and costs](#cloud-providers-and-costs) · [Licences](#licences) ·
[Where models are stored](#where-models-are-stored-and-how-to-delete-them)

---

## Transcription models

| Model | VRAM (float16) | Download | Speed | Notes |
|---|---|---|---|---|
| **large-v3** (default) | ~4.5 GB | ~3.1 GB | slow | Most accurate in every language. |
| **large-v3-turbo** | ~3 GB | ~1.6 GB | ~4x faster | Near-best accuracy. Best choice on CPU and Macs. |
| **distil-large-v3** | ~2.5 GB | ~1.5 GB | fast | **English audio only.** |
| medium | ~2.5 GB | ~1.5 GB | medium | |
| small | ~1.5 GB | ~0.5 GB | fast | |
| base | ~1 GB | ~0.15 GB | very fast | |
| tiny | ~1 GB | ~0.08 GB | very fast | Lowest accuracy. |

- On an NVIDIA GPU, Lisan tries `float16` first, then `int8_float16`, then `int8` if memory is
  short, and finally the CPU. You never have to set this yourself.
- **Accuracy matters more than speed here**: every transcription mistake is copied into every
  translation. Use large-v3 whenever your hardware allows it.
- **Rough speeds** for a 10-minute video: RTX 3060 with large-v3, about 1-2 minutes; Apple M2
  (CPU) with large-v3-turbo, about 3-5 minutes; an 8-core PC CPU with large-v3-turbo, about
  5-10 minutes; large-v3 on a CPU, roughly as long as the video or longer.
- **Fast mode (batched)** is 2-4x faster on a good GPU but uses more VRAM and is slightly less accurate.
- On Macs, faster-whisper runs on the CPU (it has no Apple GPU support); Apple Silicon CPUs are fast enough for large-v3-turbo.

The punctuation model (`1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase`, 47 languages)
is a ~1.1 GB download and runs on the CPU in a few seconds per video.

## Translation models

### Ollama (local, recommended)

Install the free [Ollama](https://ollama.com) app (the installers offer it), then download a model
once: `ollama pull qwen3:8b`. Ollama manages memory itself: if a model does not quite fit, it puts
part of it on the CPU (slower, but it works).

| Model | VRAM | Download | Quality | Notes |
|---|---|---|---|---|
| `qwen3:4b` | ~3.5 GB | ~2.5 GB | good | For 4-6 GB cards and CPUs. |
| **`qwen3:8b`** (default) | ~6 GB | ~5.2 GB | very good | Strong in 100+ languages, including Arabic. |
| `qwen3:14b` | ~10 GB | ~9.3 GB | excellent | The best local choice on 12 GB+. |
| `gemma3:4b` | ~4 GB | ~3.3 GB | good | |
| `gemma3:12b` | ~9 GB | ~8.1 GB | excellent | A very natural translator; try it against qwen3:14b. |
| `aya-expanse:8b` | ~6 GB | ~5.1 GB | very good | 23 languages, strong Arabic. **Non-commercial licence.** |

### Local model (Hugging Face Transformers), Full install only

Loads a Hugging Face chat model directly in 4-bit (bitsandbytes on NVIDIA; on Macs, without
bitsandbytes, models load unquantised and need much more memory, so use Ollama on a Mac).

| Model | VRAM (4-bit) | Download |
|---|---|---|
| `Qwen/Qwen3-4B` | ~3.5 GB | ~8 GB |
| `Qwen/Qwen3-8B` (default) | ~6 GB | ~16 GB |
| `Qwen/Qwen3-14B` | ~10.5 GB | ~30 GB |
| `CohereLabs/aya-expanse-8b` | ~6 GB | ~16 GB (gated: accept the licence on Hugging Face first, then log in; see [Troubleshooting](TROUBLESHOOTING.md#hugging-face-gated-model-401--403)) |
| `Qwen/Qwen2.5-7B-Instruct` | ~5.5 GB | ~15 GB |

The download is the full-size model; it is quantised to 4-bit while loading. If 4-bit does not
fit, Lisan falls back to splitting the model between GPU and CPU (`max_memory`) and warns you
that this is slow. **Ollama is usually the better choice**: smaller downloads, faster loading,
same model families.

### Cloud API (OpenAI-compatible)

Any service that speaks the OpenAI `/chat/completions` protocol. No VRAM needed, very fast, and
the largest models give the best quality. Only the transcript **text** is sent; your audio and
video never leave your computer. See [Cloud providers and costs](#cloud-providers-and-costs).

### NLLB-200, Full install only

Meta's dedicated translation model: 200 languages, fast and light, but less natural than an LLM,
and it ignores the video description, glossary and extra instructions. Each sentence is translated
as a whole and then split to fit the subtitle timing.

| Model | VRAM | Download |
|---|---|---|
| `facebook/nllb-200-distilled-600M` (default) | ~1.5 GB | ~2.5 GB |
| `facebook/nllb-200-distilled-1.3B` | ~3 GB | ~5.5 GB |
| `facebook/nllb-200-3.3B` | ~7 GB | ~17.6 GB |

**Licence: CC-BY-NC 4.0, non-commercial use only.** Do not use NLLB for monetised videos or client work.

---

## Recommendations by graphics memory

| Hardware | Transcription | Translation | Tips |
|---|---|---|---|
| **CPU only** | large-v3-turbo (or small for speed) | Cloud API (mini/flash model), or Ollama `qwen3:4b` (slow) | Turn on **Fast mode** only if it helps on your CPU; translation via cloud is the biggest time saver. |
| **4 GB** | large-v3-turbo | Ollama `qwen3:4b` / `gemma3:4b`, cloud API, NLLB 600M | |
| **6 GB** | large-v3 | Ollama `qwen3:4b`; `qwen3:8b` works with part of it on the CPU | |
| **8 GB** | large-v3 | Ollama `qwen3:8b`; Transformers `Qwen/Qwen3-8B` 4-bit | |
| **12 GB** | large-v3 | Ollama `qwen3:8b` (fast) or `qwen3:14b` / `gemma3:12b` (best) | See below. |
| **16 GB+** | large-v3 | Ollama `qwen3:14b`, `gemma3:12b`; Transformers `Qwen/Qwen3-14B` 4-bit comfortably; NLLB 3.3B | Fast mode is safe. |
| **Apple Silicon, 8 GB** | large-v3-turbo | Ollama `qwen3:4b`, or a cloud API | |
| **Apple Silicon, 16 GB** | large-v3-turbo | Ollama `qwen3:8b` | |
| **Apple Silicon, 32 GB+** | large-v3-turbo or large-v3 | Ollama `qwen3:14b` / `gemma3:12b` | |

**Quality vs. speed in one sentence:** large-v3 + a 12-14B translation model + the proofreading
pass is the best local quality; large-v3-turbo + `qwen3:8b` is the best speed with very good
quality; a big cloud model (GPT-4.1, Gemini 2.5 Pro) is the best quality overall.

## Recommended setup for an RTX 3060 (12 GB)

- **Transcription:** `large-v3` (about 4.5 GB; it is unloaded before translation starts).
- **Translation, everyday:** Ollama `qwen3:8b`: fast, about 6 GB, very good quality.
- **Translation, best quality:** Ollama `qwen3:14b` (about 10 GB) or `gemma3:12b` (about 9 GB),
  plus **Proofreading pass** for important videos. Close DaVinci Resolve, Premiere, games and
  browsers with many video tabs first: they use graphics memory too.
- **Transformers alternative:** `Qwen/Qwen3-14B` in 4-bit needs about **10.5 GB**, which is
  **tight** on a 12 GB card (Windows itself keeps some). Close other GPU apps; if it still runs out
  of memory, Lisan moves part of the model to the CPU (slow). `Qwen/Qwen3-8B` 4-bit (about 6 GB) or
  Ollama `qwen3:14b` are more comfortable.
- **Burning:** leave **Encoder** on Auto (NVENC).

Check what is using your GPU with `nvidia-smi` in a terminal, or with **Check system**.

---

## Cloud providers and costs

Pick a provider in the **Cloud API (OpenAI-compatible)** engine; the address is filled in for you.

| Provider | Suggested models | Notes |
|---|---|---|
| OpenAI | `gpt-4.1-mini` (default), `gpt-4.1`, `gpt-4o-mini` | Reliable, excellent in most languages. |
| Google Gemini | `gemini-2.5-flash`, `gemini-2.5-pro` | Very good multilingual quality; has a free tier (with usage limits, and free-tier data may be used to improve Google's products). |
| OpenRouter | `qwen/qwen3-235b-a22b`, `google/gemini-2.5-flash`, `deepseek/deepseek-chat` | One key for hundreds of models. |
| DeepSeek | `deepseek-chat` | Very cheap. |
| Groq | `llama-3.3-70b-versatile` | Very fast; free tier with rate limits. |
| Mistral | `mistral-large-latest` | Strong in European languages. |
| LM Studio (local) | whatever you load | Free; runs on your own computer like Ollama. |
| Custom | any | Any other OpenAI-compatible server (vLLM, llama.cpp server, a company gateway...). |

**What does it cost?** You pay per "token" (about 3/4 of an English word). As a rough guide,
one hour of talking is about 9,000 words. Including Lisan's instructions, context and the reply,
translating one hour into **one** language uses very roughly 100,000-150,000 tokens. That works out to:

- "mini"/"flash" models (gpt-4.1-mini, gemini-2.5-flash, deepseek-chat): **a few cents to about
  $0.15 per hour of video per language**,
- large models (gpt-4.1, gemini-2.5-pro): **roughly $0.30-$1 per hour per language**,
- the proofreading pass about doubles it.

Prices change often; check your provider's pricing page. Set a monthly spending limit in the
provider's dashboard if you can.

Your key can be entered in the app or provided as the `OPENAI_API_KEY` environment variable
(see [CLI.md](CLI.md#5-cloud-api-with-the-key-in-an-environment-variable)).

---

## Licences

Lisan's own code is MIT. The models are separate works with their own licences; **you** are
responsible for using them according to those licences. Summary (always check the model card):

| Model | Licence | Commercial use? |
|---|---|---|
| Whisper (all sizes, including turbo) and the faster-whisper conversions | MIT | Yes |
| distil-large-v3 | MIT | Yes |
| Punctuation model `1-800-BAD-CODE/xlm-roberta_punctuation_fullstop_truecase` | Apache-2.0 | Yes |
| Qwen3 (4B, 8B, 14B, 235B) and Qwen2.5-7B-Instruct | Apache-2.0 | Yes |
| Gemma 3 | Gemma Terms of Use (custom licence with a prohibited-use policy) | Yes, under its terms |
| Aya Expanse | CC-BY-NC 4.0 (plus Cohere's acceptable use policy) | **No** |
| NLLB-200 (all sizes) | CC-BY-NC 4.0 | **No** |
| Llama 3.3 (e.g. on Groq) | Llama 3.3 Community License | Yes, under its terms |
| Cloud models (OpenAI, Gemini, ...) | The provider's terms of service | Per the provider |

Third-party software Lisan uses: faster-whisper and CTranslate2 (MIT), punctuators (Apache-2.0 / see
PyPI), Hugging Face Transformers (Apache-2.0), PyTorch (BSD-style), Qt for Python / PySide6
(LGPL-3.0, used unmodified as a separate library), Ollama (MIT), and FFmpeg (LGPL/GPL depending on
the build; Lisan runs it as a separate program and does not include it in this repository).

---

## Where models are stored and how to delete them

| What | Where | How to delete |
|---|---|---|
| Whisper, punctuation, Hugging Face (Transformers) and NLLB models | The Hugging Face cache: `~/.cache/huggingface/hub` (Windows: `C:\Users\<you>\.cache\huggingface\hub`) | Delete the `models--...` folder of the model, or run `hf cache delete` inside Lisan's environment (older versions: `huggingface-cli delete-cache`). |
| Ollama models | `~/.ollama/models` (Windows: `C:\Users\<you>\.ollama\models`) | `ollama list` to see them, `ollama rm qwen3:14b` to delete one. |
| PyTorch and the other Python packages | The `.venv` folder inside the Lisan folder | Delete `.venv` (run the installer again to recreate it). |

To keep models on another drive, set the environment variable `HF_HOME` (for example
`D:\AI\huggingface`) for Hugging Face models and `OLLAMA_MODELS` for Ollama models, then restart
Lisan (and Ollama). Existing models can be moved into the new folder.
