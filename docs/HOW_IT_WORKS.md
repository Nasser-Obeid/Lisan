# How Lisan works

This page explains, in plain language, what happens between pressing **▶ Start** and getting
your subtitles, and why Lisan's subtitles are timed better than typical auto-captions.
(Developers: the exact algorithms and module contracts are in [ARCHITECTURE.md](ARCHITECTURE.md).)

## The pipeline at a glance

```
video ──► 1. audio ──► 2. speech to text ──► 3. punctuation ──► 4. sentences
                          (Whisper)            (repair)            and subtitle pieces
                                                                        │
          8. files and videos ◄── 7. timing ◄── 6. line breaks ◄── 5. translation
          (.srt, burned, tracks)                                    (each language)
```

1. **Audio.** ffmpeg extracts the sound track, converts it to the format Whisper expects, and
   gently evens out the volume (quiet speakers become clearer, a low rumble is filtered out).
2. **Speech to text.** Whisper writes down what is said, with the exact start and end time of
   **every word**. Silence and music are skipped by a voice detector, which also prevents Whisper
   from "hearing" words in silence.
3. **Punctuation repair.** Where Whisper left out punctuation, a separate model puts the full
   stops, commas, question marks and capital letters back.
4. **Sentences and subtitle pieces.** The words are grouped into sentences, and each sentence is
   divided into the pieces that will become subtitles.
5. **Translation.** Whole sentences are translated, piece by piece, into each language.
6. **Line breaks.** Each subtitle is wrapped into one or two balanced lines.
7. **Timing.** Each subtitle gets its final start and end time.
8. **Output.** Subtitle files are written, and videos are burned or given subtitle tracks.

Every step saves its result (see [Resume and the .lisan cache](USER_GUIDE.md#resume-and-the-lisan-cache)),
so nothing is lost if something goes wrong.

---

## Why auto-captions are often choppy

Here is a real example from a creator's video: an interview where two people talk over each
other. This is what an older script produced (the cue text is real; the times are illustrative):

```
1
00:00:12,040 --> 00:00:15,900
what time when did you uh move in with your mom again oh

2
00:00:15,900 --> 00:00:18,200
wow um how long goes that when
```

Three things went wrong:

1. **No punctuation.** On fast, noisy or overlapping speech, Whisper often returns long
   stretches without a single full stop or capital letter. The script only knew three ways to end
   a sentence: a full stop, a pause of 1.2 seconds, or 45 words. So it cut wherever one of those
   happened to fall: the question "...move in with your mom again?" is glued to "oh", and its
   answer "Oh, wow." is torn in half across two subtitles.
2. **Fragments were translated.** Each broken piece was translated without its other half. A
   translator (human or AI) cannot translate half a question well.
3. **The translation was cut by length.** The Arabic text was then chopped into subtitles by
   character count, with no idea where the original pieces started and ended. One Arabic subtitle
   ended up containing the end of one sentence and the beginning of the next:

   ```
   متى انتقلت للعيش مع أمك مجددًا؟ يا إلهي، منذ متى
   ```

   ("When did you move back in with your mom? Oh wow, since when...") while the speaker was
   still saying something else. Viewers read words before or after they are spoken.

## What Lisan does instead

### 1. Repair the punctuation first

In **Auto** mode, Lisan looks for long runs of words (25 or more) without a sentence ending.
Only those stretches go through a punctuation model, which predicts the full stops, commas,
question marks and capital letters. The model only changes punctuation and capitals, never the
words themselves, and **never the timings**: each predicted mark is attached to the exact word
it belongs to.

```
What time... when did you, uh, move in with your mom again? Oh, wow. Um, how long goes that?
When did you...
```

The sentences now end where the speaker's sentences end. (Whisper misheard "how long **ago was**
that" as "how long **goes** that". No timing algorithm can fix a misheard word; that is what the
optional transcript review is for: fix it once, and every translation is right.)

### 2. Plan the subtitles on the original speech

Each sentence is divided into subtitle pieces by comparing all the possible ways to cut it and
choosing the one that reads best. A good place to cut is:

- after a comma, semicolon, colon or dash,
- at a pause in the speech (a pause of 1 second or more always starts a new subtitle),
- before words like "and", "but", "so", "because", "which", "when", "well"...

A bad place is after "the", "a", "of", "to", "my", "is"... or between a number and its unit.
Pieces should not be too short (at least 3 words or 1 second, unless the whole sentence is
shorter), not too long (two lines, 7 seconds at most), and there should be as few as possible:
a short sentence stays in one subtitle.

```
1  What time... when did you, uh,
   move in with your mom again?
2  Oh, wow.
3  Um, how long goes that?
```

Each piece knows exactly which words it contains, so it knows exactly when they are spoken.

### 3. Translate whole sentences, piece by piece

The translator receives **the whole sentence**, already divided into its pieces, plus the
previous sentences for context, your description of the video, your glossary and rules for the
target language. It must return a translation **for each piece**. It may move a word to the
neighbouring piece when the grammar of the target language needs it (Arabic and English put
words in different orders), but each translated piece stays tied to its original piece, and
inherits its exact start and end time:

```
1  متى انتقلت للعيش مع والدتك مجددًا؟
2  يا إلهي.
3  منذ متى كان ذلك؟
```

Now each Arabic subtitle is on screen while that part is being spoken, and no subtitle mixes two
sentences. Lisan checks every answer: the number of pieces must match, no piece may be empty, and
the text must be in the right script (for example no stray Chinese or English inside Arabic). If
an answer is wrong, it asks again for that sentence alone, and as a last resort translates the
sentence as a whole and divides it at punctuation and word boundaries in proportion to the
original pieces. NLLB-200, which cannot follow such instructions, always uses that last method.

### 4. Lines that read well

Each subtitle gets at most two lines of similar length. Lisan never leaves a single word alone on
a line, prefers to break after punctuation, and avoids ending a line on a small word like "the" or
"of". Chinese, Japanese and Thai, which are written without spaces, are broken between characters,
never before a closing punctuation mark. A translation that is too long for two lines is divided
again over time. For right-to-left languages (Arabic, Persian, Urdu, Hebrew), an invisible
right-to-left mark is added to each line so punctuation appears on the correct side.

### 5. Timing that feels natural

- A subtitle appears **0.05 s before** its first word and stays **0.35 s after** its last word,
  which matches how people read.
- It stays on screen long enough to be **read**: at least 1 second, and longer for long lines,
  using a reading speed suited to each language (17 characters per second for English, 15 for
  Arabic, 9 for Chinese). It never runs into the next subtitle and never stays longer than 7
  seconds.
- **Gaps shorter than 0.6 s are closed**, so the text does not flash on and off during continuous
  speech.
- During a long silence, the subtitle disappears once it has been read, instead of lingering.
- Subtitles never overlap and always come in order.

All of these values can be changed on the **Timing** tab.

---

## Memory management (why Lisan does not run out of graphics memory)

AI models are big, and a typical creator's graphics card has 6-12 GB of memory, which DaVinci
Resolve, a browser or a game may also be using. Lisan is careful with it:

- **One model at a time.** Transcription, punctuation and translation run one after another, never
  together. You need room for the biggest model, not for all of them.
- **Each model runs in its own separate process.** When a stage finishes, its process closes, and
  the operating system gets back **every byte** of memory it used. Nothing builds up from video to
  video, so a batch of 50 videos behaves like 50 single videos.
- **Automatic fallbacks.** Before loading a model, Lisan checks how much memory is free and picks
  the best setting that fits. If memory still runs out:
  - Whisper is retried with a lighter setting (16-bit, then 8-bit), and finally on the CPU;
  - a local translation model sends fewer sentences per request (8, then 4, 2, 1), and as a last
    resort is split between the graphics card and normal memory (slower, and Lisan tells you so);
  - Ollama is told to unload its model when Lisan is done, so the memory is free for your editor
    or the next video.
- **Progress is saved after every step and every translated batch.** A crash or an "out of
  memory" error never throws away finished work; press **▶ Start** again to continue.
- The window itself never loads any AI model, so it stays responsive while the work runs.

If memory problems persist, see [CUDA out of memory](TROUBLESHOOTING.md#cuda-out-of-memory) for
what to change.
