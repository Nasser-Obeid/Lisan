# Quick start: your first subtitled video

This guide takes you from nothing to a finished subtitled video. No programming knowledge is
needed. It takes about 15 minutes, most of it waiting for downloads.

> العربية: [دليل البدء السريع بالعربية](QUICKSTART.ar.md)

**What you need**

- Windows 10 or 11, macOS 12 or newer, or a recent Linux.
- About 10 GB of free disk space (more if you want several translation models).
- An internet connection for the installation and the first run.
- Recommended: an NVIDIA graphics card with 6 GB of memory or more, or an Apple Silicon Mac.
  Lisan also works without one, just more slowly.

---

## Step 1: Download Lisan

On the Lisan GitHub page, click the green **Code** button, then **Download ZIP**.

- **Windows:** right-click the ZIP file > **Extract All...** and extract it to a short, simple
  path such as `C:\Lisan`. Do not run Lisan from inside the ZIP, and avoid folders synced by
  OneDrive if you can.
- **macOS:** double-click the ZIP; move the extracted folder somewhere permanent, for example
  your home folder or `Applications`.
- **Linux:** extract the ZIP, or clone it:
  `git clone https://github.com/Nasser-Obeid/Lisan.git`

(If you use git, cloning makes updating easier later: `update.bat` / `./update.sh` then
downloads new versions for you.)

## Step 2: Run the installer

| Windows | macOS | Linux |
|---|---|---|
| Double-click **`install.bat`** | Double-click **`install.command`**. The first time, macOS may refuse: right-click it > **Open** > **Open**. You need [Homebrew](https://brew.sh) installed first; the installer tells you the command if it is missing. | Open a terminal in the folder and run **`./install.sh`** |

A window opens and the installer explains each step as it goes.

**Windows notes**

- If Windows shows "Windows protected your PC", click **More info** > **Run anyway**. Lisan is not
  signed by a company, so Windows warns about every new file.
- If Python is missing, the installer offers to install Python 3.12 for you. When it has done
  so, **close the window and double-click `install.bat` again**.

## Step 3: Answer the question

The installer asks one main question:

```
[1] Full  - recommended for NVIDIA GPU users. Local transcription AND local
            translation models (Hugging Face, NLLB) with PyTorch. Download: about 4-5 GB.
[2] Light - local transcription, translation through Ollama or a cloud API.
            No PyTorch, much smaller download (about 0.3-1.5 GB).
```

Press **Enter** to accept the suggestion (Full if an NVIDIA card was found, otherwise Light).
Not sure? Choose **Light**: it does everything most creators need when combined with Ollama.

Then it offers to install **Ollama** (a free app that runs the translation AI on your computer)
and to download the recommended translation model **qwen3:8b** (about 5.2 GB). Say **yes** to
both unless you plan to use a cloud translator.

The installer finishes with a system check. You can run it again at any time: it skips the
steps that are already done.

## Step 4: Start Lisan

- **Windows:** double-click the **Lisan** shortcut on your Desktop (or `run.bat` in the folder).
- **macOS:** double-click **`run.command`**. Keep the Terminal window that opens; closing it
  closes Lisan.
- **Linux:** open **Lisan** from your applications menu, or run `./run.sh`.

## Step 5: Add a video

Drag a video file (or a whole folder) onto **"Drop videos here or click to browse"** on the
left, or click it to choose files. MP4, MOV, MKV, WebM and audio files all work. The video
appears in the queue below.

## Step 6: Choose the languages

Open the **Languages & Output** tab:

- **Spoken language:** leave it on **Auto-detect**, or choose the language people speak in the
  video (more reliable for short clips or videos that start with music).
- **Translate to:** type a language name in the search box and tick it. Tick as many as you
  like. Leave it empty if you only want subtitles in the original language.

## Step 7: Choose what you want to get

Under **What do you want to get?**:

| You want... | Tick |
|---|---|
| Subtitle files to upload to YouTube or import into Premiere / DaVinci Resolve | **Subtitle files (.srt)** (on by default) |
| A video for Shorts, Reels or TikTok with the subtitles drawn in | **Burn subtitles into the video (hard subtitles)**, then pick the **Burn language** |
| One video file with every language as a track viewers can switch | **Video with selectable subtitle tracks** |

Keep **Include subtitles in the original language** on if you also want, for example, English
subtitles for an English video.

**Save to:** by default, results go into a folder next to each video called
`<video name> - subtitles`.

If you burn subtitles in, have a look at the **Subtitle Style** tab: pick a **Preset** and check
the live preview on a frame of your video.

## Step 8: Press ▶ Start

The progress bar at the bottom shows each stage (preparing audio, transcribing, punctuation,
translating, writing files, burning). You can keep working in other apps meanwhile.
**■ Cancel** stops safely; finished work is kept and reused next time.

## Step 9: Find your files

When the status says it is done, click **Open output folder**. For `My Video.mp4` translated to
Arabic you will find:

```
My Video - subtitles/
  My Video.en.srt            subtitles in the original language
  My Video.ar.srt            Arabic subtitles
  My Video.ar.burned.mp4     if you chose to burn Arabic in
  My Video.subtitled.mkv     if you chose selectable subtitle tracks
```

There is also a hidden `.lisan` folder: Lisan's memory of the work. Leave it there if you might
run the video again; it makes the second run much faster.

**What now?** Upload the `.srt` files to YouTube (YouTube Studio > Subtitles > Add language >
Upload file > With timing), import them into your editor, or post the burned video.

---

## The first run is slower (one-time downloads)

The first time you use a model, Lisan downloads it. This happens once; afterwards it is reused.

| What | Size | Time at 50 Mbit/s |
|---|---|---|
| Transcription model Large v3 | about 3 GB | about 8-10 min |
| Transcription model Large v3 Turbo | about 1.6 GB | about 4-5 min |
| Punctuation model | about 1.1 GB | about 3 min |
| Ollama translation model qwen3:8b (if not done by the installer) | about 5.2 GB | about 15 min |
| Ollama qwen3:14b (optional, better quality) | about 9.3 GB | about 25 min |

The progress bar shows the download. After that, a 10-minute video on an RTX 3060 typically takes
a few minutes from start to finished subtitles (longer with many languages or burning in).

## If something goes wrong

1. Click **Check system** at the bottom of the window. It checks your graphics card, ffmpeg,
   Ollama and the installed packages, and tells you what is missing in plain words.
2. Look at the **Log** tab for the exact error message.
3. Find the message in [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). The most common
   problems (missing CUDA files on Windows, out of graphics memory, Ollama not running, ffmpeg
   not found) are all there with fixes.

Next: [the User guide](docs/USER_GUIDE.md) explains every option, with recommended settings for
YouTube, Shorts and Reels, podcasts and more.
