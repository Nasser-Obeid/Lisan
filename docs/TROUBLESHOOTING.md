# Troubleshooting

**Start here:** click **Check system** at the bottom of the Lisan window (or run
`lisan-cli --check`). It tests your graphics card, CUDA libraries, ffmpeg, Ollama and the
installed packages, and says in plain words what is wrong. Then find your symptom below.

**Contents**

- Installing: [Python not found](#python-not-found-windows) · [PowerShell execution policy](#powershell-execution-policy) ·
  [macOS "unidentified developer"](#macos-cannot-be-opened-because-it-is-from-an-unidentified-developer) ·
  [Linux: no suitable Python](#linux-no-python-310-312) · [Downloads fail](#downloads-fail-during-installation)
- Starting: [Qt "xcb" plugin error on Linux](#linux-could-not-load-the-qt-platform-plugin-xcb) · [Lisan does not open](#lisan-does-not-open-or-closes-immediately)
- GPU: [CUDA / cuDNN DLL errors on Windows](#cudnn_ops64_9dll-or-cublas64_12dll-not-found-windows) ·
  [CUDA out of memory](#cuda-out-of-memory) · [Slow on CPU](#very-slow--not-using-the-gpu)
- Tools and services: [ffmpeg not found](#ffmpeg-not-found) · [Ollama not running / model not found](#ollama-is-not-running-or-model-not-found) ·
  [Cloud API errors](#cloud-api-errors-401-429-) · [Hugging Face gated model](#hugging-face-gated-model-401--403)
- Results: [Wrong language detected](#wrong-language-detected) · [Names misspelled](#names-and-terms-are-misspelled) ·
  [Subtitles early or late](#subtitles-are-slightly-early-or-late) · [Arabic punctuation on the wrong side](#arabic-punctuation-appears-on-the-wrong-side) ·
  [Burned Arabic shows boxes](#burned-in-arabic-or-other-script-shows-empty-boxes)
- [Where the logs are](#where-the-logs-are) · [Reporting a bug](#still-stuck-reporting-a-bug)

---

## Installing

### Python not found (Windows)

The installer looks for Python 3.10, 3.11 or 3.12 (64-bit). It ignores the "python" shortcut that
Windows includes, which only opens the Microsoft Store.

- Let the installer install Python 3.12 with winget when it asks, then **close the window and run
  `install.bat` again** (Windows only sees the new Python in a new window).
- Without winget (older Windows 10): install "App Installer" from the Microsoft Store, or download
  Python 3.12 from [python.org](https://www.python.org/downloads/windows/), tick **Add python.exe
  to PATH**, then run `install.bat` again.
- Python 3.13 or newer alone is not enough on Windows: install 3.12 next to it (they do not conflict).

### PowerShell execution policy

`install.bat` runs the installer with `-ExecutionPolicy Bypass` for that run only, so you should
never see this. If you start `scripts\install.ps1` yourself and get "running scripts is disabled
on this system", run it like this instead:

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1
```

To activate the environment in PowerShell (`.venv\Scripts\Activate.ps1`) you may need
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. On a company computer where this is
locked by policy, ask your IT department, or use `cmd` and `.venv\Scripts\activate.bat`.

### macOS: "cannot be opened because it is from an unidentified developer"

macOS blocks scripts downloaded from the internet until you approve them once.

- **Right-click** (or Control-click) `install.command` > **Open** > **Open**. Do the same once for
  `run.command`. The installer then clears the block for Lisan's own scripts.
- Or: **System Settings > Privacy & Security**, scroll down, and click **Open Anyway**.
- If it says "could not be executed because you do not have appropriate access privileges", the
  files lost their "executable" flag (this happens with some unzip tools). In Terminal:

  ```bash
  cd /path/to/lisan
  chmod +x *.command *.sh
  xattr -dr com.apple.quarantine .
  ```

### Linux: no Python 3.10-3.12

Some distributions ship only a newer Python (3.13 is accepted with a warning; 3.14 is not yet
supported by every package). The easiest fix is [uv](https://docs.astral.sh/uv/):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
PYTHON="$(uv python find 3.12)" ./install.sh
```

On Debian/Ubuntu, if the error says the venv module is missing: `sudo apt install python3-venv`
(or `python3.12-venv` for a specific version).

### Downloads fail during installation

- Check your internet connection, VPN and proxy, then simply run the installer again: it continues
  where it stopped.
- You need about 10 GB of free space for a Full install (PyTorch alone is about 3 GB).
- Antivirus software sometimes blocks pip; add an exception for the Lisan folder.
- Behind a company proxy, set `HTTPS_PROXY` (for example `set HTTPS_PROXY=http://proxy:8080` in
  `cmd`) before running the installer.

---

## Starting

### Linux: "Could not load the Qt platform plugin "xcb""

Full message: `qt.qpa.plugin: From 6.5.0, xcb-cursor0 or libxcb-cursor0 is needed to load the Qt
xcb platform plugin.` The window toolkit needs a few system libraries:

```bash
# Debian / Ubuntu / Mint
sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libegl1 libxcb-icccm4 libxcb-keysyms1 libxcb-render-util0
# Fedora
sudo dnf install xcb-util-cursor libxkbcommon-x11 mesa-libEGL
# Arch
sudo pacman -S xcb-util-cursor libxkbcommon-x11
```

Running `./install.sh` again also installs them. On a Wayland desktop you can also try
`QT_QPA_PLATFORM=wayland ./run.sh`.

### Lisan does not open, or closes immediately

- **Windows:** double-click `run_debug.bat`. It starts Lisan with a console window that stays
  open and shows the error.
- **macOS / Linux:** run `./run.sh` in a terminal and read the message.
- Look for `crash.log` in the settings folder (see [Where the logs are](#where-the-logs-are)).
- Run the installer again: it repairs a broken or half-finished installation.

---

## GPU problems

### "cudnn_ops64_9.dll" or "cublas64_12.dll" not found (Windows)

Typical messages: `Could not locate cudnn_ops64_9.dll`, `Library cublas64_12.dll is not found or
cannot be loaded`, `Invalid handle. Cannot load symbol cudnnCreateTensorDescriptor`.

Transcription on an NVIDIA GPU needs two NVIDIA libraries: **cuBLAS for CUDA 12** and **cuDNN 9**.
The installer adds them (Light install: the `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` packages;
Full install: they come with PyTorch), and Lisan tells Windows where to find them.

1. Run `install.bat` again. If Lisan was installed before you put the NVIDIA card in, or before
   installing the driver, this adds the missing libraries.
2. Or install them by hand, in a `cmd` window in the Lisan folder:

   ```
   .venv\Scripts\python -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
   ```

3. Update the NVIDIA driver ([nvidia.com/drivers](https://www.nvidia.com/drivers), or the NVIDIA
   app). CUDA 12 needs a 2023 or newer driver; the Full install's CUDA 12.8 PyTorch works best with a 2025 or newer driver.
4. Do not copy DLLs into `C:\Windows\System32`, and remove old cuDNN 8 folders from your `PATH` if
   you installed CUDA by hand years ago: an old cuDNN found first causes exactly this error.
5. Workaround while you fix it: set **Models > Device** to **CPU**.

On Linux the equivalent error mentions `libcudnn_ops.so.9` or `libcublas.so.12`; the same packages
fix it (`./install.sh` again).

### CUDA out of memory

**What Lisan already does for you:** it loads one model at a time, each in its own process, checks
the free memory first, and when memory runs out it retries automatically with lighter settings:
Whisper goes from 16-bit to 8-bit and then to the CPU; a local translation model sends fewer
sentences per request (8, 4, 2, 1) and finally splits itself between GPU and CPU (slow). Finished
work is saved, so pressing **▶ Start** again continues where it stopped. The **Log** tab shows each
fallback.

**What you can change:**

1. **Close other programs that use the graphics card**: DaVinci Resolve, Premiere, After Effects,
   OBS, games, and browsers with video or hardware acceleration. Check with `nvidia-smi` in a
   terminal.
2. Use a smaller translation model: `qwen3:8b` instead of `qwen3:14b`; Transformers
   `Qwen/Qwen3-8B` instead of `Qwen/Qwen3-14B` (the 14B in 4-bit needs about 10.5 GB).
3. Prefer **Ollama** over **Local model (Hugging Face Transformers)**: Ollama moves part of a
   model to the CPU by itself when it does not fit.
4. Turn **Fast mode (batched, slightly less accurate)** off; it uses more memory.
5. Lower **Advanced > Batch size** on the Models tab to 4 or 2.
6. Use **large-v3-turbo** instead of large-v3 on 4 GB cards.

See [MODELS.md](MODELS.md#recommendations-by-graphics-memory) for what fits in how much memory.

### Very slow / not using the GPU

- Run **Check system**. If it says CUDA is not available although you have an NVIDIA card: update
  the driver, then run the installer again (it installs the GPU libraries only when it sees a
  working `nvidia-smi`).
- If you chose **Full** on a PC without an NVIDIA GPU at the time, PyTorch is the CPU version;
  running the installer again with the card present replaces it.
- **On a CPU, slow is normal.** Large-v3 on a CPU can take as long as the video or longer. Use
  **large-v3-turbo** or **small**, and a **Cloud API** for translation, which is the biggest speed-up.
- On a Mac, transcription always runs on the CPU (faster-whisper has no Apple GPU support);
  large-v3-turbo is the sweet spot. Ollama translation does use the Apple GPU.
- Burning: leave **Encoder** on **Auto** so a hardware encoder is used.

---

## Tools and services

### ffmpeg not found

Lisan needs `ffmpeg` and `ffprobe` to read and write video. It looks on your `PATH` and in the
Lisan folder under `tools/ffmpeg/bin`.

- **Windows:** run `install.bat` again; it installs ffmpeg with winget or downloads a portable
  copy. By hand: download [ffmpeg-release-essentials.zip](https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip),
  open it, and copy `ffmpeg.exe` and `ffprobe.exe` from its `bin` folder into
  `<Lisan folder>\tools\ffmpeg\bin\`.
- **macOS:** `brew install ffmpeg-full`. Since January 2026, Homebrew's regular `ffmpeg` package
  no longer includes libass, which Lisan needs to burn subtitles into the video. `ffmpeg-full`
  does; Lisan finds it automatically even though Homebrew doesn't put it on your `PATH`.
- **Linux:** `sudo apt install ffmpeg` / `sudo dnf install ffmpeg` (Fedora: enable
  [RPM Fusion](https://rpmfusion.org) first; the default `ffmpeg-free` cannot encode H.264 for
  burned videos) / `sudo pacman -S ffmpeg`.
- **Restart Lisan** after installing ffmpeg, so it sees the new `PATH`.

**"This ffmpeg cannot burn subtitles (it was built without libass)"**: your ffmpeg can read and
write video but not draw subtitles on it. `.srt` files and selectable tracks still work. To burn
subtitles, install a full build: macOS `brew install ffmpeg-full`, Windows
`winget install -e --id Gyan.FFmpeg`, Linux your distribution's regular `ffmpeg` package.
**Check system** shows whether libass is available.

### Ollama is not running, or model not found

**"Connection refused" / "Could not connect to Ollama at http://localhost:11434"**: Ollama is not
running.

- **Windows:** start **Ollama** from the Start menu (it lives in the system tray).
- **macOS:** open the **Ollama** app.
- **Linux:** `sudo systemctl start ollama` (or run `ollama serve` in a terminal).
- If Ollama runs on another computer, enter its address in the Ollama server field (for example
  `http://192.168.1.20:11434`) and start Ollama there with `OLLAMA_HOST=0.0.0.0`.
- Not installed? Get it from [ollama.com/download](https://ollama.com/download), or run the Lisan
  installer again.

**"model 'qwen3:14b' not found"**: download it once, in a terminal:

```
ollama pull qwen3:14b
```

The name in Lisan must match `ollama list` exactly, including the part after the colon.

### Cloud API errors (401, 429, ...)

- **401 / "invalid API key"**: the key is wrong, expired, or for a different provider than the
  address. Copy it again from the provider's dashboard.
- **404 / "model not found"**: the model name does not exist at that provider; pick one from the
  list or check the provider's model page.
- **429 / "rate limit" / "quota"**: you sent too much too fast (free tiers are strict), or your
  account has no credit. Wait and press **▶ Start** again (finished batches are cached), lower
  **Batch size**, or add credit.
- **Timeouts**: the provider is slow; try again later or use a faster model.

### Hugging Face gated model (401 / 403)

Some models (for example `CohereLabs/aya-expanse-8b`) require you to accept their licence first.
The error mentions `GatedRepoError`, `401 Client Error` or "Access to model ... is restricted".

1. Open the model's page on [huggingface.co](https://huggingface.co), sign in, and accept the
   licence.
2. Create an access token at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens)
   ("Read" is enough).
3. Log in from Lisan's environment, in a terminal in the Lisan folder:

   ```
   # Windows
   .venv\Scripts\hf auth login
   # macOS / Linux
   .venv/bin/hf auth login
   ```

   With older versions of the Hugging Face tools the command is `huggingface-cli login`. You can
   also set the token as the `HF_TOKEN` environment variable instead.
4. Restart Lisan.

---

## Results

### Wrong language detected

Auto-detect listens to the start of the video. Music, silence, an intro in another language or a
very short clip can fool it, and then Lisan transcribes (or even translates) in the wrong
language. Set **Spoken language** on the **Languages & Output** tab to the real language and run
again (the transcript is redone because the setting changed).

### Names and terms are misspelled

- Add them to **Models > Names & terms (optional)**, separated by commas. Whisper then spells them
  correctly much more often.
- Add them to the **Glossary** with the translation you want (`Ahmed = أحمد`), so every language
  uses the same spelling.
- Turn on **Let me review and edit the transcript before translating** and fix the rest by hand.

### Subtitles are slightly early or late

- **Each subtitle appears a little late:** increase **Show before speech** on the **Timing** tab
  (for example from 0.05 s to 0.15 s).
- **Subtitles disappear too quickly:** increase **Keep after speech** (for example 0.5 s), or lower
  the **Reading speed** (fewer characters per second means longer on screen).
- **Text flashes on and off:** increase **Close gaps shorter than** (for example 0.8 s).
- **Everything is shifted by the same amount** (for example all subtitles 1 second late): this
  usually comes from the editor, not from Lisan. Make sure the subtitles were made from the
  **final export** of the video, and that your editor's timeline starts at 00:00:00:00 (some
  templates start at 01:00:00:00).
- **Timing drifts more and more over a long video:** the video may have a variable frame rate
  (common with phone and screen recordings). Re-export it with a constant frame rate and run
  Lisan on that file.

### Arabic punctuation appears on the wrong side

In right-to-left text, a question mark or full stop at the end of a line can jump to the wrong
side in some players. Lisan adds an invisible right-to-left mark (U+200F) to each Arabic, Persian,
Urdu and Hebrew line to prevent this.

- Keep this on (it is on by default; the job preset field is `"rtl_marks": true`).
- If a tool shows the marks as odd characters, turn them off in a job preset
  (`"rtl_marks": false`, see [CONFIGURATION.md](CONFIGURATION.md)).
- Some editors have limited right-to-left support for subtitle tracks (older Premiere Pro
  versions in particular). If the text looks wrong only inside your editor, burn the subtitles
  with Lisan instead, or update the editor.
- Use a font made for Arabic (Noto Sans Arabic, Cairo, Tajawal, Arial).

### Burned-in Arabic (or other script) shows empty boxes

The chosen font has no letters for that script. On the **Subtitle Style** tab choose a font that
does, such as **Arial**, **Noto Sans Arabic**, **Cairo** or **Tajawal** for Arabic (Noto Sans CJK
for Chinese/Japanese/Korean, Noto Sans Devanagari for Hindi), or click **Use font file…** and pick a
`.ttf`/`.otf` file. Check the live preview with **Preview language** set to that language. On Linux,
installing `fonts-noto-core` (Debian/Ubuntu) gives you good fonts for most scripts.

---

## Where the logs are

| Log | Where | What it contains |
|---|---|---|
| **Log tab** | In the app; **Copy log** copies it | Everything from the current session |
| **job.log** | `<output folder>/.lisan/job.log` (a hidden folder next to your results) | The detailed log of the last run of that video |
| **crash.log** | The settings folder: **Tools > Open settings folder** (Windows `%APPDATA%\lisan`, macOS `~/Library/Application Support/lisan`, Linux `~/.config/lisan`) | Errors that closed the app |
| Console | `run_debug.bat` (Windows) or `./run.sh` in a terminal | Messages printed while starting |

## Still stuck? Reporting a bug

Open an issue on GitHub (**Issues > New issue > Bug report**) and include:

1. the output of **Check system** (or `lisan-cli --check`),
2. the `job.log` of the video (or the copied **Log** tab), and `crash.log` if the app closed,
3. what you did, what you expected and what happened, and your operating system and graphics card.

Before posting, check that nothing private is in what you paste (an API key, client names in file paths).
