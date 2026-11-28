# Lisan user guide

This guide explains every part of the Lisan window and recommends settings for common jobs.
If you have never used Lisan, start with the [Quick start](../QUICKSTART.md).

**Contents**

- [The main window](#the-main-window)
- [Tab 1: Languages & Output](#tab-1-languages--output)
- [Tab 2: Models](#tab-2-models)
- [Tab 3: Subtitle Style](#tab-3-subtitle-style)
- [Tab 4: Timing](#tab-4-timing)
- [Tab 5: Log](#tab-5-log)
- [Recommended settings for common goals](#recommended-settings-for-common-goals)
- [Reviewing and editing the transcript](#reviewing-and-editing-the-transcript)
- [Glossary tips](#glossary-tips)
- [Editing an SRT and burning it again](#editing-an-srt-and-burning-it-again)
- [Job presets](#job-presets)
- [Resume and the .lisan cache](#resume-and-the-lisan-cache)
- [Output files and naming](#output-files-and-naming)
- [Coming from add_arabic_subs.py](#coming-from-add_arabic_subspy)
- [Updating](#updating)
- [Uninstalling](#uninstalling)

---

## The main window

### The "Videos" panel (left)

- **Drop videos here or click to browse**: drag video or audio files, or whole folders, onto
  this area, or click it to pick files. Supported: `.mp4 .mkv .mov .avi .webm .m4v .flv .wmv
  .mpg .mpeg .ts .mts` and audio `.mp3 .wav .m4a .flac .ogg .opus .aac .wma`.
- **The queue** lists every video with its status (waiting, working, done, or failed with the
  reason). Videos are processed one after another, with the settings on the right.
  Selecting a video also shows it in the style preview.
- **Remove**: take the selected videos off the queue (files on disk are not touched).
- **Clear finished**: remove every finished video from the queue.
- **Open output folder**: open the folder with the results of the selected video.

### The bottom bar

- **Progress bar with a stage label**: shows what Lisan is doing (for example preparing audio,
  downloading a model, transcribing, restoring punctuation, translating to Arabic, burning) and
  how far along it is.
- **▶ Start**: process the queue.
- **■ Cancel**: stop as soon as it is safe. Work that is already finished (the transcript and
  every translated batch) is kept and reused when you press Start again.
- **Check system**: checks your graphics card and its free memory, ffmpeg, Ollama, and the
  installed packages, and explains anything that is missing. Run it first when something does
  not work, and paste its output into bug reports.

### Menus

- **File**
  - **Add videos...**: same as clicking the drop zone.
  - **Load job preset...** / **Save job preset...**: load or save *all* settings as a `.json`
    file (see [Job presets](#job-presets)).
  - **Quit**
- **Tools**
  - **Burn an existing .srt into a video...**: burn a subtitle file you have edited (see
    [Editing an SRT and burning it again](#editing-an-srt-and-burning-it-again)).
  - **Check system...**: same as the button.
  - **Open settings folder**: the folder with Lisan's settings and crash log.
- **Help**: links to the documentation and version information.

---

## Tab 1: Languages & Output

### Spoken language

The language people speak in the video. **Auto-detect** listens to the start of the video and
works well most of the time. Choose the language yourself when:

- the video starts with music, silence or a short intro in another language,
- people mix languages, or the clip is very short,
- auto-detection got it wrong once (Lisan then transcribes in the wrong language).

### Translate to

A searchable checklist of target languages. Type part of a name in English or in the language
itself (`Arabic`, `العربية`, `fr`...), tick as many as you like, and remove one by clicking its
chip. **Leave it empty to get subtitles in the original language only.**

### What do you want to get?

| Option | What you get | Good for |
|---|---|---|
| **Subtitle files (.srt)** | One `.srt` per language | YouTube, Premiere, DaVinci Resolve, CapCut, almost every player |
| **Also .vtt** | WebVTT files | Web players, some platforms |
| **Also .ass** | Styled subtitles with your font, colours and position | VLC, mpv, anime players |
| **Burn subtitles into the video (hard subtitles)** | A new video with the text drawn into the picture. Choose the language(s) in **Burn language**; one video is made per language. | Instagram, TikTok, Shorts, Reels, X, WhatsApp |
| **Video with selectable subtitle tracks** | One copy of the video with every language inside it as a track that viewers can turn on and off. Choose **MKV** (best: keeps styling, plays in VLC/mpv/Plex) or **MP4** (wider compatibility with phones and QuickTime, plain text only). The video is not re-encoded, so this is fast and lossless. | Sharing a file with viewers who speak different languages, archiving |
| **Include subtitles in the original language** | Also creates subtitles in the spoken language (for example English subtitles for an English video), not only translations | Accessibility, YouTube captions |

Burning re-encodes the video (see [Video encoding](#video-encoding)); it takes about as long as
a normal export from your editor. Note that YouTube ignores tracks embedded in a file: upload
the `.srt` files to YouTube instead.

### Save to

- **Next to each video (in a '<name> - subtitles' folder)**: the default. For
  `D:\Videos\My Video.mp4` the results go to `D:\Videos\My Video - subtitles\`.
- **This folder:** with **Choose a folder…**: everything goes into the folder you choose, and
  each video still gets its own subfolder named after it (`<your folder>\My Video\`), so a batch
  never mixes files.

---

## Tab 2: Models

### Transcription (speech to text)

- **Model**: the Whisper model that turns speech into text.
  - **Large v3** (default): the most accurate in every language. About 4.5 GB of graphics
    memory, 3 GB download.
  - **Large v3 Turbo**: nearly as accurate and about 4x faster. The best choice without an NVIDIA
    GPU and on Macs.
  - **Distil Large v3**: fast, **English audio only**.
  - **Medium**, **Small**, **Base**, **Tiny**: lighter and faster, less accurate.
  You can also type any faster-whisper model name, Hugging Face repository or local folder.
  See [MODELS.md](MODELS.md).
- **Device**: **Auto** (default: NVIDIA GPU if available, otherwise CPU), the NVIDIA GPU
  (CUDA), or **CPU**. Choose CPU only if the GPU gives errors.
- **Names & terms (optional)**: names of people, places, brands and jargon that appear in the
  video, separated by commas: `Ahmed Al-Masri, DaVinci Resolve, Ramadan, LUT`. Whisper uses them as a
  hint and spells them correctly far more often. Keep it short and relevant.
- **Fast mode (batched, slightly less accurate)**: processes several pieces of audio at once.
  2-4x faster on a good GPU, uses more graphics memory, and is slightly less accurate. Leave it
  off for the best quality.
- **Fix missing punctuation**:
  - **Auto** (recommended): repairs only the stretches where Whisper left out punctuation (25
    or more words in a row without a full stop). Clean transcripts are left alone.
  - **Always**: re-punctuates everything. Try it if Auto still gives very long sentences.
  - **Off**: keep Whisper's punctuation exactly.
  The punctuation model runs on the CPU, so it needs no graphics memory. See
  [How Lisan works](HOW_IT_WORKS.md).
- **Let me review and edit the transcript before translating**: after transcription, Lisan
  pauses and opens an editor so you can fix mistakes before they are translated into every
  language. See [Reviewing and editing the transcript](#reviewing-and-editing-the-transcript).

### Translation

**Engine**: who translates.

| Engine | Runs on | Cost | Install type | Best for |
|---|---|---|---|---|
| **Ollama (local, recommended)** | Your GPU (or CPU), through the free [Ollama](https://ollama.com) app | Free | Light or Full | Most people. Private, good quality, manages memory well. |
| **Local model (Hugging Face Transformers)** | Your GPU, loaded in 4-bit | Free | **Full only** | People who want a specific Hugging Face model. |
| **Cloud API (OpenAI-compatible)** | The provider's servers | Pay per use (some free tiers) | Light or Full | Slow or no GPU, top quality with big models, many languages fast. |
| **NLLB-200** | Your GPU or CPU | Free | **Full only** | Very fast, light, 200 languages. Less natural; **non-commercial licence**. |
| **No translation** | - | - | - | Subtitles in the original language only. |

**Engine-specific fields**

- **Ollama**: the model name exactly as Ollama knows it (`qwen3:8b`, `qwen3:14b`, `gemma3:12b`,
  `aya-expanse:8b`...) and the server address (default `http://localhost:11434`; change it only
  if Ollama runs on another computer). Download a model once with `ollama pull qwen3:14b`.
- **Local model (Hugging Face Transformers)**: the Hugging Face model id (`Qwen/Qwen3-8B`,
  `Qwen/Qwen3-14B`...) and the quantisation (4-bit by default; 8-bit or none need much more memory).
  The first use downloads the full-size model (Qwen3 8B is about 16 GB, Qwen3 14B about 30 GB).
- **Cloud API (OpenAI-compatible)**: pick a provider (OpenAI, Google Gemini, OpenRouter,
  DeepSeek, Groq, Mistral, LM Studio, or a custom server); this fills in the address. Paste your
  API key and pick or type a model. If you leave the key empty, Lisan uses the `OPENAI_API_KEY`
  environment variable. Keys are saved in your local settings file (see [SECURITY.md](../SECURITY.md)).
- **NLLB-200**: choose the size: 600M (about 1.5 GB of graphics memory), 1.3B (about 3 GB) or
  3.3B (about 7 GB).

**Helping the translator** (all AI engines except NLLB, which ignores these)

- **What is the video about? (helps accuracy)**: one or two sentences, for example "A cooking
  video: a chef explains a Moroccan tagine recipe to beginners" or "Police interview from a
  true-crime documentary; two detectives and a suspect". This is the single most useful setting
  for good translations: it decides tone, vocabulary and who is speaking to whom.
- **Glossary**: one term per line, written `source term = translation`. The translator always
  uses your translation. See [Glossary tips](#glossary-tips).
- **Extra instructions**: anything else, in plain words: "Keep the speaker's jokes informal",
  "Use 'vous', never 'tu'", "Translate 'bro' as a friendly form of address, not literally".
- **Proofreading pass (slower, higher quality)**: after translating, the model reviews its own
  translation against the original and fixes mistakes and awkward phrasing. Takes roughly twice
  as long. Recommended for important videos.
- **Advanced**:
  - **Batch size** (default 8): how many sentences are sent in one request. Larger is faster;
    smaller is gentler on graphics memory and on small models. Lisan halves it automatically if
    memory runs out.
  - **Temperature** (default 0.1): how "creative" the model may be. Keep it low for faithful
    translations.

---

## Tab 3: Subtitle Style

The style is used for burned-in videos and `.ass` files. (`.srt` files carry no style; the
player or YouTube decides how they look.)

- **Preset**: a starting point you can then adjust.
  - **Classic**: white text with a black outline, at the bottom. Works on any video.
  - **YouTube Box**: text on a semi-transparent dark box, like YouTube's captions.
  - **Cinema**: a quieter look for films and documentaries.
  - **Bold Yellow**: bold yellow text with a strong outline, very readable on bright footage.
  - **Shorts / Reels**: large, bold text placed higher up, for vertical 9:16 videos.
- **Font**: any installed font, or **Use font file…** to pick a `.ttf`/`.otf` file directly (handy
  for brand fonts or fonts you have not installed). For Arabic, Persian or Urdu choose a font that
  has those letters: Arial, Noto Sans Arabic, Cairo, Tajawal, Segoe UI.
- **Size (% of video height)**: the text height relative to the video, so it looks the same on 720p,
  1080p and 4K. Default 5.2%. Vertical videos usually look best at 4-5%.
- **Bold / Italic**.
- **Colours**: text, outline, box and shadow.
- **Outline width** and **Shadow**: in pixels at 1080p (scaled for other sizes).
- **Background**: **None** (outline only) or **Box** with an **opacity** (0 = invisible, 1 = solid).
- **Position**: **Bottom**, **Middle** or **Top**, with a **vertical margin** (distance from
  the edge, % of the height).
- **Bilingual (show original language small above the translation)**: burns two languages at
  once: the original in smaller, pale yellow text, the translation below it. Great for language
  learners and bilingual audiences.
- **Live preview**: shows your style on a real frame of the selected video. Use **Preview
  language** to see each target language (check that Arabic letters connect correctly and that
  long German or French lines still fit).

---

## Tab 4: Timing

These settings control how text is split into subtitles and how long each stays on screen. The
defaults follow professional subtitling guidelines; most people never need to change them.

| Setting | Default | What it does |
|---|---|---|
| Characters per line | 42 (0 = auto per language) | Maximum line length. **0** uses each language's own limit (40 for Arabic, 18 for Chinese, 20 for Japanese...). Use 0 when translating into Chinese, Japanese, Korean or Thai; for vertical videos try 28-32. |
| Lines per subtitle | 2 | Use 1 for Shorts/Reels. |
| Minimum time on screen | 1.0 s | Even short subtitles stay at least this long. |
| Maximum time on screen | 7.0 s | Longer subtitles are split. |
| Show before speech | 0.05 s | The subtitle appears slightly before the first word, which feels natural. |
| Keep after speech | 0.35 s | The subtitle stays slightly after the last word, so viewers can finish reading. |
| Close gaps shorter than | 0.6 s | Short gaps between subtitles are closed, so text does not flash on and off during continuous speech. |
| New subtitle after a pause of | 1.0 s | A pause this long always starts a new subtitle. |
| New sentence after a pause of | 3.0 s | A pause this long ends the sentence even without punctuation. |
| Reading speed | 0 = auto | Characters per second viewers can read. Auto uses each language (17 for English, 15 for Arabic, 9 for Chinese...). A subtitle stays up long enough to be read, without running into the next one. |

**Subtitles feel early or late?** Increase **Show before speech** (for example 0.15) if text appears
too late, or **Keep after speech** if it disappears too fast. See also
[Troubleshooting](TROUBLESHOOTING.md#subtitles-are-slightly-early-or-late).

### Video encoding

Used only when burning subtitles in.

- **Encoder**: **Auto** (default) picks the fastest one your computer has: **NVENC** (NVIDIA),
  **VideoToolbox** (Mac), **QSV** (Intel), **AMF** (AMD), or **CPU x264** (works everywhere,
  slowest, best quality per megabyte). If a hardware encoder fails, Lisan falls back to CPU x264.
- **Quality (CRF)**: lower = better quality and bigger files. 18 (default) is visually lossless;
  20-23 is fine for social media.
- **Preset**: CPU speed vs. compression. `medium` (default) is a good balance; `fast` or
  `veryfast` finishes sooner with slightly bigger files.

---

## Tab 5: Log

Everything Lisan does, step by step, including warnings (for example "out of graphics memory,
retrying with a smaller setting") and the full error text if something fails. The **Copy log**
button copies it so you can paste it into a bug report. The same log is saved for each video in
`<output folder>/.lisan/job.log`.

---

## Recommended settings for common goals

### YouTube long-form (10 minutes to 2 hours)

- **What do you want to get?**: **Subtitle files (.srt)** only. Upload one per language in
  YouTube Studio > Subtitles > Add language > Upload file > With timing. Include the original
  language: YouTube's own auto-captions are usually worse.
- **Models**: Large v3, Fix missing punctuation **Auto**, Ollama `qwen3:8b` (or `qwen3:14b` /
  `gemma3:12b` on 12 GB+), a sentence in **What is the video about?**.
- **Timing**: defaults.
- Turn on **Let me review and edit the transcript before translating** for important uploads.

### Shorts, Reels and TikTok (vertical)

- **What do you want to get?**: **Burn subtitles into the video (hard subtitles)**, **Burn
  language** = the language of your audience (choose several to get one video per language).
- **Subtitle Style**: **Shorts / Reels** preset, size 4-5%, position **Middle** or **Bottom**
  with a vertical margin of 15-20% (to stay clear of the app's buttons and captions).
- **Timing**: **Lines per subtitle** = 1, **Characters per line** = 28-32, **Maximum time on
  screen** = 3-4 s. Short, punchy subtitles are easier to read on a phone.

### Podcasts and long conversations

- **Models**: Large v3; **Fix missing punctuation** = **Always** if speakers talk fast and the
  sentences come out very long; **Fast mode** on if you have a strong GPU and many hours of audio.
- **Translation**: describe the show and the hosts in **What is the video about?**; put the
  hosts' and guests' names in **Names & terms** and the glossary.
- Audio-only files (`.mp3`, `.wav`, `.m4a`) work: you get subtitle files.

### Interviews with crosstalk (people talking over each other)

- **Spoken language**: set it explicitly (crosstalk confuses auto-detection).
- **Fix missing punctuation**: **Auto** or **Always**. This is exactly the case the punctuation
  repair is for; see [How Lisan works](HOW_IT_WORKS.md).
- **Timing**: lower **New subtitle after a pause of** to 0.7 s so each speaker's turn is more
  likely to start a new subtitle.
- **Review the transcript**: crosstalk is where Whisper makes most mistakes. Fix them once in the
  review editor and every translation benefits.
- **What is the video about?**: say who is talking ("an interviewer and two guests, informal").

### Many languages at once

- Tick all of them in **Translate to**. The transcript is made once; with local engines the model
  is loaded once and translates into every language before it is unloaded.
- Use **Characters per line** = **0** so each language gets its own line length.
- Remember the glossary applies to every language (see [Glossary tips](#glossary-tips)).
- A cloud API (for example a "mini"/"flash" model) is the fastest way to do 5+ languages on a
  modest computer.

### DaVinci Resolve and Premiere Pro workflow

Make the subtitles with Lisan, then finish the edit in your editor:

1. In Lisan, tick **Subtitle files (.srt)** (and the languages you need). Burning is not needed.
2. **DaVinci Resolve**: in the Media Pool, right-click > **Import Subtitle...** (or **File >
   Import > Subtitle...**), choose the `.srt`, and drag it onto the timeline. It becomes a
   subtitle track you can style and edit. Repeat for each language (one track per language). To
   burn in from Resolve, use the Deliver page > Subtitle Settings > **Export Subtitle** >
   **Burn into video**; or export separate subtitle files.
3. **Premiere Pro**: **File > Import**, choose the `.srt`, then drag it onto the timeline above
   your video. Premiere creates a captions track; style it in the Essential Graphics / Properties
   panel. One track per language.
4. Import the subtitles into the **final cut** of your video. If you cut the video after making the
   subtitles, the timings no longer match; export the final cut and run Lisan on it.

---

## Reviewing and editing the transcript

Every mistake in the transcript ends up in every translation, so fixing it first is the most
effective way to improve quality.

1. On the **Models** tab, tick **Let me review and edit the transcript before translating**.
2. Press **▶ Start**. After transcription and punctuation, the review dialog opens with the
   transcript, one sentence per row, with its time.
3. Correct misheard words, names and punctuation. Timings of the words you do not change are
   kept exactly; changed words get new timings worked out from their neighbours.
4. Confirm the dialog. Lisan saves the edited transcript and continues with translation and
   the outputs.

The edited transcript is saved in `.lisan/transcript.json`. If you run the same video again
with the same transcription settings, your edits are reused.

Command-line users can do the same in two steps with `--transcribe-only` and
`--from-transcript`; see [CLI.md](CLI.md#examples).

## Glossary tips

The **Glossary** forces specific translations. Write one term per line:

```
Ramadan = رمضان
DaVinci Resolve = DaVinci Resolve
color grading = étalonnage
Abu Ahmed = أبو أحمد
```

- Use it for **names, brands, technical terms and catchphrases** that must always be translated
  the same way, or that must **not** be translated (write the term on both sides, as with
  `DaVinci Resolve` above).
- Write the source term the way it appears in the transcript (spelling counts; case does not
  matter much).
- Keep it short: 5-50 relevant lines work better than a dictionary of 1,000 entries.
- The glossary is **shared by all target languages**. When you translate into several languages
  at once, use it for terms that stay the same in every language (brand names, spellings), or
  translate one language at a time with its own glossary. Save each glossary in a job preset to
  reuse it.
- For names that Whisper misspells, also add them to **Names & terms (optional)**: that fixes
  the transcript itself, so the right name reaches the translator.

## Editing an SRT and burning it again

`.srt` files are plain text: open them in any text editor (Notepad, TextEdit), in
[Subtitle Edit](https://www.nikse.dk/subtitleedit) (Windows, free) or [Aegisub](https://aegisub.org).
Keep the format: number, time line, text, blank line. Save as **UTF-8**.

Then burn the corrected file:

1. **Tools > Burn an existing .srt into a video...**
2. Choose the video and the edited `.srt`.
3. Lisan burns it with the current **Subtitle Style** and **Video encoding** settings. No AI step
   runs again, so this is quick.

Command line: `lisan-cli "My Video.mp4" --from-srt "My Video - subtitles/My Video.ar.srt"` (see
[CLI.md](CLI.md)).

## Job presets

**File > Save job preset...** saves every setting (languages, outputs, models, translation
helpers, style, timing and encoding) to a `.json` file. **File > Load job preset...** brings them
back. Use presets for recurring jobs: "Shorts in Arabic and French", "Podcast, English only",
"Client X with glossary". The same files work with the command line (`--config`). The format is
documented in [CONFIGURATION.md](CONFIGURATION.md).

A preset may contain your cloud API key if you entered one: remove it before sharing the file.

Lisan also remembers your last settings automatically between sessions.

## Resume and the .lisan cache

Inside every output folder Lisan keeps a hidden `.lisan` folder:

```
.lisan/transcript.json           the transcript with word timings (also your edits)
.lisan/translations.<lang>.json  translation cache, saved after every batch
.lisan/job.log                   the log of the last run
```

Thanks to it:

- **Re-running a video skips finished work.** If the transcript exists and the transcription
  settings (model, spoken language, names & terms, punctuation...) are the same, transcription is
  skipped. Translations already in the cache are not requested again.
- **Nothing is lost on a crash, cancel or "out of memory".** Press **▶ Start** again and Lisan
  continues from the last saved batch.
- **Adding a language later is cheap**: only the new language is translated.
- **Changing the style or outputs only redoes the output step** (writing files, burning).

To force a fresh start, delete the `.lisan` folder (or a single `translations.<lang>.json` to redo
one language), or use `--no-cache` on the command line. On Windows, hidden folders are shown with
File Explorer > View > Show > Hidden items; on macOS press Cmd+Shift+. in Finder.

## Output files and naming

For `My Video.mp4` with **Translate to** = Arabic and French, the spoken language English, and
every output ticked:

```
My Video - subtitles/
  My Video.en.srt             original language (Include subtitles in the original language)
  My Video.ar.srt             one per target language
  My Video.fr.srt
  My Video.ar.vtt             Also .vtt
  My Video.ar.ass             Also .ass (styled)
  My Video.ar.burned.mp4      Burn subtitles into the video: one per burn language
  My Video.subtitled.mkv      Video with selectable subtitle tracks (.mp4 if you chose MP4)
  .lisan/                     cache and log (hidden)
```

The language part of each name is the language code (`en`, `ar`, `fr`, `zh`, `zh-TW`...), which
YouTube, Resolve and media players recognise.

---

## Coming from add_arabic_subs.py

Lisan grew out of the `add_arabic_subs.py` script (English video to Arabic subtitles with
Qwen3 14B). Everything it did is still possible, with better results:

| Old script | Lisan (app) | Lisan (command line) |
|---|---|---|
| `python add_arabic_subs.py video.mp4` | Translate to: Arabic, tick Burn, Burn language: Arabic | `lisan-cli video.mp4 --to ar --burn ar` |
| English only (`language="en"` was fixed) | **Spoken language**: Auto-detect or any language | `--from auto` (or `--from en`) |
| Arabic only | Any number of languages | `--to ar,fr,es` |
| `--llm Qwen/Qwen3-14B` (Transformers, 4-bit) | Engine: Local model (Hugging Face Transformers), model `Qwen/Qwen3-14B`; or Ollama `qwen3:14b` (recommended, same model family) | `--translator transformers --model Qwen/Qwen3-14B` or `--translator ollama --model qwen3:14b` |
| `--whisper large-v3` | Models > Model | `--whisper large-v3` |
| `--prompt "Names: Ahmed, Resolve"` | **Names & terms (optional)** | `--terms "Ahmed, Resolve"` |
| `--glossary terms.txt` (`English = Arabic`) | **Glossary** (same `source term = translation` format: paste the file's lines) | `--glossary terms.txt` |
| `--refine` | **Proofreading pass (slower, higher quality)** | `--refine` |
| `--transcribe-only`, edit `video.en.txt`, then `--from-en` | **Let me review and edit the transcript before translating** | `--transcribe-only`, edit `<video>.en.txt`, then `--from-transcript ".../<video>.en.txt"` |
| `--from-srt video.ar.srt` (re-burn an edited SRT) | **Tools > Burn an existing .srt into a video...** | `--from-srt video.ar.srt` |
| `--no-burn` | Burning is off unless you tick it | Default (burn only with `--burn`) |
| `--font "Arial"` | **Subtitle Style** > Font (or **Use font file…**) | Job preset `"style": {"font": ...}` |
| Black box style | **YouTube Box** preset | Job preset |
| `--out-dir DIR` | **Save to** > a chosen folder (each video gets a subfolder) | `--out DIR` |
| `--no-preprocess` | Job preset `"audio_cleanup": false` | Job preset |
| `--no-rtl-marks` | Job preset `"rtl_marks": false` | Job preset |

**Files have new names and a new place.** The old script wrote `video.ar.srt`, `video.ar.mp4`,
`video.en.txt`, `video.sentences.json` and `video.cues.json` next to the video. Lisan writes
`video.ar.srt`, `video.en.srt` and `video.ar.burned.mp4` into `video - subtitles/`, and keeps
the transcript in `.lisan/transcript.json`. Old `.en.txt` files cannot be loaded; run the video
again (the transcript is made once and then cached).

**What changed in the results** (details in [How Lisan works](HOW_IT_WORKS.md)):

- Missing punctuation is restored before sentences are built, so cues no longer start or end in
  the middle of a phrase ("again oh" / "wow um").
- Subtitles are planned on the original speech and the translation is made to match each piece,
  instead of cutting the Arabic by character count, so one Arabic subtitle no longer mixes the end
  of one sentence with the start of the next.
- Timing follows professional rules (lead-in, linger 0.35 s instead of 0.15 s, gap closing,
  Arabic reading speed 15 characters per second instead of 17).
- Out-of-memory errors are handled automatically, and finished work is never lost.
- Works without an NVIDIA GPU, with Ollama or cloud translators, and on macOS and Linux.

---

## Updating

- **Windows:** double-click `update.bat`.
- **macOS / Linux:** run `./update.sh`.

If you downloaded a ZIP (no git), download the new ZIP, extract it over your Lisan folder (keep
the `.venv` folder), then run the update script to refresh the packages. Your settings, presets
and downloaded models are kept.

## Uninstalling

Lisan does not install itself system-wide. To remove it:

1. Delete the Lisan folder (this also removes its private Python environment, `.venv`, and the
   portable ffmpeg in `tools\ffmpeg` if the installer downloaded one).
2. Delete the shortcut: Windows: the **Lisan** shortcut on the Desktop; Linux:
   `~/.local/share/applications/lisan.desktop`.
3. Optional: delete the settings folder (**Tools > Open settings folder** shows it):
   Windows `%APPDATA%\lisan`, macOS `~/Library/Application Support/lisan`, Linux `~/.config/lisan`.
4. Optional: delete downloaded models to free disk space. Transcription, punctuation, Hugging Face
   and NLLB models live in the Hugging Face cache, `~/.cache/huggingface` (Windows:
   `C:\Users\<you>\.cache\huggingface`). Delete the folders you no longer need inside `hub`.
5. Ollama and its models are managed separately: remove a model with `ollama rm qwen3:8b`, and
   uninstall Ollama like any other app if you no longer need it.

Your output folders (`<name> - subtitles`) are yours; Lisan never deletes them.

Python, ffmpeg and Homebrew packages installed by the installers (through winget, apt, brew...)
stay installed, as other programs may use them; remove them with the same tool if you want.
