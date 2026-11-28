# Lisan architecture (developer reference)

Lisan turns a video into accurately timed subtitles in its original language and in any number
of target languages. It can write subtitle files, burn subtitles into the video, and embed them as
selectable tracks. Everything can run locally on the user's own GPU, and it can also use Ollama or
any OpenAI-compatible API for translation.

## Golden rules

1. **The GUI process never imports torch, transformers, faster_whisper or ctranslate2.** Anything
   that loads a model runs in a *spawned* worker subprocess (`lisan/core/worker.py`). When the
   subprocess exits, the OS frees every byte of VRAM it held, so there are no leaks and no
   fragmentation between stages and between videos.
2. **Only one model is in memory at a time.** The stages run in order: transcription, then
   punctuation, then translation, each in its own process.
3. **Every stage saves its result**, in `<output>/.lisan/`, so a crash, an out-of-memory error or a
   cancel never loses finished work. Re-running a job resumes from the cache.
4. **Pure-Python logic is separate from model code.** `segment`, `punctuate` (alignment part),
   `timing`, `linebreak`, `align`, `writers` and `style` have no heavy imports and are unit-tested.
5. Heavy imports go *inside* functions, never at module top level, in every module under
   `lisan/core/` and `lisan/translate/`.

## Package layout

```
lisan/
  __init__.py          version, APP_NAME
  __main__.py          `python -m lisan` -> GUI;  `python -m lisan cli ...` -> CLI
  models.py            Word, Chunk, Sentence, Transcript, Cue, SubtitleTrack, TranslationItem, JobResult
  config.py            JobConfig (+ Transcription/Translation/Segmentation/Style/Output configs), paths
  languages.py         Language table: codes, NLLB codes, RTL, no-space scripts, reading speeds
  progress.py          Reporter, CallbackReporter, QueueReporter, CancelToken, Cancelled
  cli.py               argparse CLI
  core/
    gpu.py             device detection, VRAM query, CUDA DLL/lib path setup, OOM detection
    worker.py          run_in_subprocess(): spawn, progress relay, cancel/kill, error transport
    audio.py           ffmpeg/ffprobe discovery, audio extraction, media probing, frame grab
    transcribe.py      faster-whisper with automatic compute-type/device fallback
    punctuate.py       punctuation restoration + true-casing, aligned back onto word timings
    segment.py         words -> sentences, sentence -> chunks (cue planning, dynamic programming)
    align.py           fallback: split a translated sentence into N pieces matching source chunks
    linebreak.py       balanced 1-2 line wrapping (word-based or character-based scripts)
    timing.py          final cue timing: lead-in, linger, min/max duration, reading speed, gap closing
    writers.py         SRT / VTT / ASS / JSON writers + SRT reader
    style.py           StyleConfig -> ASS [V4+ Styles], presets, color conversion
    video.py           burn (hard subs, NVENC fallback to x264), embed (soft tracks, no re-encode)
    pipeline.py        orchestrates a job; transcribe_video(), produce_outputs(), run_job()
  translate/
    __init__.py        get_translator(cfg) factory, list of backends + suggested models
    base.py            Translator ABC
    prompts.py         system/user prompt builders, JSON protocol
    protocol.py        LLM batching, JSON parsing, validation, retries, fallbacks (shared by LLM backends)
    cache.py           per-language translation cache (JSON on disk)
    ollama.py          Ollama HTTP API (/api/chat), unload with keep_alive=0 when done
    openai_compat.py   any OpenAI-compatible /chat/completions endpoint (OpenAI, OpenRouter, Groq, LM Studio, ...)
    transformers_llm.py local HF causal LM, 4-bit/8-bit bitsandbytes, OOM back-off
    nllb.py            NLLB-200 via transformers (fast, light MT model; whole sentence + align.split)
  gui/
    app.py             QApplication bootstrap, theme, high-DPI, exception hook
    main_window.py     main window
    ...                widgets (drop zone, language picker, style editor + live preview, queue, log)
```

## Cross-module contracts (exact signatures)

### core/punctuate.py
```python
def needs_restoration(words: list[Word], min_run: int = 25) -> bool
def restore(words: list[Word], cfg: TranscriptionConfig, language: str, reporter: Reporter) -> list[Word]
    # Loads the ONNX model (`punctuators` package) - call it inside a worker subprocess.
    # Falls back to heuristic_restore() if the package or model is unavailable (logs a warning).
def apply_restored_text(words: list[Word], restored_tokens: list[str]) -> list[Word]
    # Pure: aligns model output tokens to original words (difflib on normalised forms) and copies
    # punctuation and casing onto the matching words. Timings are never changed.
def heuristic_restore(words: list[Word], language: str) -> list[Word]
    # Pure fallback: adds sentence ends at long pauses, capitalises sentence starts, etc.
```

### core/segment.py
```python
def sanitize_words(words: list[Word]) -> list[Word]
    # Fixes Whisper timestamp artifacts: zero/negative durations, overlaps, implausibly long words
    # at segment edges (start pulled into the silence before, end stretched into the silence after).
def build_sentences(words: list[Word], cfg: SegmentationConfig, language: str) -> list[Sentence]
def plan_chunks(sentence: Sentence, cfg: SegmentationConfig, language: str) -> list[Chunk]
def plan_all(sentences: list[Sentence], cfg: SegmentationConfig, language: str) -> None   # fills .chunks
def retime_edited_sentence(original_words: list[Word], new_text: str, start: float, end: float) -> list[Word]
    # For the transcript review editor: keep timings of unchanged words (difflib), interpolate the rest.
```

### core/align.py
```python
def split_translation(text: str, source_chunks: list[Chunk], target_lang: str) -> list[str]
    # Returns exactly len(source_chunks) strings (some may be "" only if the text is too short).
```

### core/linebreak.py
```python
def wrap(text: str, max_chars: int, max_lines: int, lang: str) -> str   # joined with "\n"
def visual_len(text: str) -> int   # character count ignoring RLM/LRM marks and line breaks
                                   # (CJK line limits in languages.py are already in characters)
```

### core/timing.py
```python
def build_cues(sentences: list[Sentence], texts: dict[int, list[str]] | None,
               cfg: SegmentationConfig, lang: str) -> list[Cue]
    # texts=None means "use the source chunk text" (original-language track).
    # texts[sentence_id][i] is the text for sentence.chunks[i].
    # Wraps lines (linebreak.wrap), splits over-long cues, then finalize().
def finalize(cues: list[Cue], cfg: SegmentationConfig, lang: str) -> list[Cue]
```

### core/writers.py
```python
def write_srt(cues, path, rtl: bool = False) -> None
def write_vtt(cues, path, rtl: bool = False) -> None
def write_ass(cues, path, style: StyleConfig, width: int, height: int, rtl: bool = False,
              secondary: list[Cue] | None = None) -> None   # secondary = bilingual top/smaller track
def write_json(cues, path) -> None
def read_srt(path) -> list[Cue]
def srt_timestamp(t: float) -> str ; def ass_timestamp(t: float) -> str
```

### core/style.py
```python
PRESETS: dict[str, dict]          # name -> StyleConfig field overrides
def apply_preset(style: StyleConfig, name: str) -> StyleConfig
def ass_color(hex_rgb: str, opacity: float = 1.0) -> str    # "#RRGGBB" -> "&HAABBGGRR"
def ass_style_line(name: str, style: StyleConfig, width: int, height: int, secondary: bool = False) -> str
def scaled(px_at_1080: float, height: int) -> float
```

### core/audio.py
```python
def ffmpeg_path() -> str ; def ffprobe_path() -> str        # PATH, then <repo>/tools/ffmpeg/, then imageio-ffmpeg
def probe(video: str) -> dict   # {"duration": float, "width": int, "height": int, "fps": float,
                                #  "has_audio": bool, "audio_streams": int, "video_codec": str}
def extract_audio(video: str, wav_out: str, cleanup: bool, cancel: CancelToken | None = None) -> None
def grab_frame(video: str, t: float, png_out: str) -> bool   # GUI style preview background
def run_ffmpeg(args: list[str], reporter, cancel, duration: float | None = None, cwd: str | None = None) -> None
    # Runs ffmpeg with -progress pipe:1, reports progress, kills on cancel, raises RuntimeError with stderr tail.
```

### core/transcribe.py  (runs inside a worker subprocess)
```python
def transcribe_worker(audio_path: str, cfg_dict: dict, reporter: Reporter) -> dict
    # returns {"language": str, "language_probability": float, "duration": float,
    #          "words": [Word.to_dict()...], "model": str, "device": str, "compute_type": str}
```

### core/worker.py
```python
def run_in_subprocess(fn: Callable, args: tuple, reporter: Reporter, cancel: CancelToken,
                      label: str) -> Any
    # fn must be a top-level importable function taking (*args, reporter) and returning picklable data.
    # Spawn context. Relays QueueReporter events. On cancel: kill the child and raise Cancelled.
    # On child exception: re-raise WorkerError(message, traceback_text, is_oom: bool) in the parent.
class WorkerError(RuntimeError): is_oom: bool; traceback_text: str
```

### translate/base.py
```python
class Translator(ABC):
    needs_subprocess: bool         # True for local GPU backends
    def __init__(self, cfg: TranslationConfig, reporter: Reporter): ...
    def load(self) -> None
    def unload(self) -> None
    def translate(self, items: list[TranslationItem], source_lang: str, target_lang: str,
                  cancel: CancelToken | None = None) -> dict[int, list[str]]
        # Returns {sentence_id: [text per chunk]}; len must equal len(item.chunks).
```
LLM backends implement `complete(system: str, user: str, max_tokens: int) -> str` and inherit
`translate` from `protocol.LLMTranslator`, which does the batching, prompting, parsing, validation,
retries and fallbacks.

### translate/__init__.py
```python
def get_translator(cfg: TranslationConfig, reporter: Reporter) -> Translator
def translate_worker(items_dicts: list[dict], source_lang: str, cfg_dict: dict, cache_dir: str,
                     reporter: Reporter) -> dict[str, dict[int, list[str]]]
    # Subprocess entry point: loads the model ONCE, translates into every target language,
    # writes the cache after each batch, unloads, returns {lang: {sid: [texts]}}.
BACKENDS: list[dict]  # [{"id": "ollama", "label": "...", "suggested_models": [...], "needs": "..."}]
```

### core/pipeline.py
```python
def transcribe_video(video: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken) -> Transcript
    # audio extract -> transcribe (subprocess) -> sanitize -> punctuation (subprocess if model) ->
    # build_sentences -> save <out>/.lisan/transcript.json. Uses the cached transcript if it exists
    # and the transcription settings hash matches.
def produce_outputs(video: str, transcript: Transcript, cfg: JobConfig, reporter: Reporter,
                    cancel: CancelToken) -> JobResult
    # plan_all chunks -> translate every target language (one subprocess for local backends) ->
    # build_cues per language -> write files -> burn / embed -> JobResult
def run_job(video: str, cfg: JobConfig, reporter: Reporter, cancel: CancelToken) -> JobResult
```

## The subtitle segmentation and timing algorithm

This section explains why the old script produced choppy subtitles and how Lisan fixes it.

**Root cause (from a real user file).** On noisy or overlapping speech Whisper often returns long
stretches with no punctuation and no capitalisation ("what time when did you uh move in with your
mom again oh wow um how long goes that when did you realize..."). The old splitter only knew three
rules: sentence-ending punctuation, a 1.2 s silence, and a 45-word cap. So it cut sentences in
random places, and the translation was cut the same way. Each fragment was then translated without
its other half, and the Arabic was split again by character proportion.

**Lisan's approach:**

1. **Sanitise word timings** (`segment.sanitize_words`). Fix overlaps, clamp abnormal word durations
   at segment edges, and drop empty tokens.
2. **Restore punctuation where it is missing** (`punctuate`). In `auto` mode, any run of 25 or more
   words without sentence-final punctuation is stripped of punctuation, lower-cased and passed
   through a multilingual punctuation, true-casing and sentence-boundary model (`punctuators`,
   47 languages, ONNX, runs on the CPU, so it needs no VRAM). The output tokens are aligned back to
   the original words, so the timings stay exact. If the model is unavailable, a heuristic using
   pauses and capitalisation is used instead.
3. **Build sentences** (`segment.build_sentences`). Split on sentence-final punctuation (handling
   abbreviations like "Dr." and "a.m.", decimals, and ellipses), on silences of at least
   `sentence_pause` (3 s), and on a safety cap. Sentences are the translation unit.
4. **Plan chunks on the source side** (`segment.plan_chunks`). Dynamic programming over word
   boundaries finds the split of each sentence into cues with the lowest total cost. The costs:
   - *Hard constraints* (a large penalty, never violated if any alternative exists): a cue must not
     exceed `max_lines * max_chars_per_line` characters or `max_cue_duration`.
   - *Boundary quality* (lower is better):
     - Strong bonus: a split after a comma, semicolon, colon or dash, or before a quote.
     - Bonus: a split where the pause between words is at least 0.25 s; the longer the pause, the
       bigger the bonus.
     - A pause of at least `chunk_pause` (1 s) forces a split.
     - Bonus: a split before a conjunction, relative pronoun or discourse marker (and, but, or, so,
       because, which, that, when, if, while, although, then, okay, well...). The word lists are
       per source language, with an English default.
     - Penalty: a split after an article, determiner, preposition, auxiliary verb or possessive
       ("the", "a", "of", "to", "my", "is", "will"...), or between a number and its unit.
   - *Shape*: chunks that are too short (fewer than 3 words or under `min_cue_duration`, unless they
     are a whole sentence) are penalised. The cost grows smoothly as a chunk moves away from the
     ideal length.
   - *Fewer chunks are better*: each extra chunk carries a small cost, so short sentences stay whole.
5. **Translate whole sentences while keeping the chunk structure** (`translate/protocol.py`). The
   LLM gets a numbered batch of sentences, each given as a list of chunks, plus previous context, a
   glossary, a description of the video and per-language rules. It must return JSON with **the same
   number of segments per sentence**, each segment translating its source chunk. The model may move
   words between neighbouring segments when the target grammar needs it. Each translated segment
   inherits its chunk's exact start and end times, so the cue is on screen while that part is being
   spoken.
   - Validation: the segment count must match, segments must be non-empty, and the text must be in
     the target script (no leaked Chinese or Latin text where it doesn't belong).
   - Fallback 1: retry that sentence alone.
   - Fallback 2: translate the sentence as plain text and `align.split_translation` it into N pieces,
     proportionally to source chunk lengths, snapping to punctuation and word boundaries.
   - NLLB, which cannot follow instructions, always uses fallback 2.
6. **Wrap lines** (`linebreak.wrap`). Produce at most 2 balanced lines, never with a one-word line,
   preferring breaks after punctuation and avoiding a line that ends on a function word. Scripts
   without spaces (Chinese, Japanese, Thai) break by character, avoiding a break before closing
   punctuation. A translated cue too long for 2 lines is split again in time.
7. **Finalise timing** (`timing.finalize`):
   - start = first word start minus `lead_in`.
   - end = last word end plus `linger`.
   - The cue is extended to satisfy the minimum duration and the reading speed (cps per language),
     but never into the next cue minus `min_gap`, and never beyond `max_cue_duration`.
   - Gaps shorter than `close_gap` (0.6 s) are closed by extending the previous cue, so subtitles
     don't flash on and off during continuous speech.
   - Cues never linger through a long silence beyond what reading speed needs.
   - Overlaps are removed and the output is monotonic.

## Memory and robustness (12 GB GPUs and smaller)

- Every model stage runs in its own spawned process. On exit, all of its VRAM is returned.
- Before loading, the worker reads the free VRAM (`torch.cuda.mem_get_info` if torch is present,
  otherwise `nvidia-smi`) and picks the best setting that fits.
  - Whisper: `float16`, then `int8_float16`, then `int8`, then CPU `int8`.
  - Local LLM: 4-bit on the GPU, then GPU with CPU offload (`max_memory`). The user is warned that
    this is slow.
- Errors are classified as out-of-memory (`is_oom`) by message. On OOM the worker retries
  automatically one level down and logs a clear explanation.
- LLM batches shrink on OOM (8, then 4, then 2, then 1 sentence per request) and
  `torch.cuda.empty_cache()` runs between batches.
- Translation progress is cached after every batch, so a crash resumes where it stopped.
- Ollama models are unloaded at the end (`keep_alive: 0`) so VRAM is free for the next video or
  for the user's editor.
- On Windows, the `torch/lib` folder and the pip `nvidia/*/bin` folders are added to the DLL search
  path, so CTranslate2 finds cuBLAS and cuDNN. On Linux, `LD_LIBRARY_PATH` is set *before* workers
  are spawned.
- Under `pythonw`, `sys.stdout` and `sys.stderr` are `None`, which breaks tqdm and Hugging Face
  progress bars. Workers redirect them to a log file.

## Output files

For `My Video.mp4` with targets `ar` and `fr`, the default output folder is
`My Video - subtitles/`:

```
My Video.en.srt            original language
My Video.ar.srt            translations (one per target)
My Video.fr.srt
My Video.ar.burned.mp4     if burn-in was selected (one video per burn language)
My Video.subtitled.mkv     if embed was selected (all languages as selectable tracks)
.lisan/transcript.json     editable transcript (cache; enables resume)
.lisan/translations.<lang>.json
.lisan/job.log
```
