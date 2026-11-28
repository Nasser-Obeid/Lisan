"""Pure-Python helpers for the GUI (no Qt imports, so they can be unit-tested anywhere).

Everything here is about *data*: which files to add, what sample text to preview, how to word
a status, and whether a job is ready to start.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional

from .. import languages
from ..catalog import AUDIO_EXTENSIONS, MEDIA_EXTENSIONS, VIDEO_EXTENSIONS

# ----------------------------------------------------------------------------- sample texts
SAMPLE_TEXTS: dict[str, str] = {
    "en": "This is how your subtitles will look\nYou can change the font and colours",
    "ar": "هذا مثال على شكل الترجمة\nيمكنك تغيير الخط والألوان",
    "es": "Así se verán tus subtítulos\nPuedes cambiar la fuente y los colores",
    "fr": "Voici à quoi ressembleront vos sous-titres\nVous pouvez changer la police et les couleurs",
    "de": "So sehen deine Untertitel aus\nDu kannst Schriftart und Farben ändern",
    "zh": "这是字幕的显示效果\n你可以更改字体和颜色",
    "zh-TW": "這是字幕的顯示效果\n你可以更改字型和顏色",
    "ja": "字幕はこのように表示されます\nフォントや色を変更できます",
    "ko": "자막은 이렇게 표시됩니다\n글꼴과 색상을 바꿀 수 있습니다",
    "ru": "Так будут выглядеть ваши субтитры\nВы можете изменить шрифт и цвета",
    "hi": "आपके उपशीर्षक ऐसे दिखेंगे\nआप फ़ॉन्ट और रंग बदल सकते हैं",
    "tr": "Altyazılarınız böyle görünecek\nYazı tipini ve renkleri değiştirebilirsiniz",
    "fa": "زیرنویس‌های شما این‌گونه دیده می‌شوند\nمی‌توانید قلم و رنگ‌ها را تغییر دهید",
    "ur": "آپ کے سب ٹائٹل ایسے نظر آئیں گے\nآپ فونٹ اور رنگ بدل سکتے ہیں",
    "he": "כך ייראו הכתוביות שלך\nאפשר לשנות את הגופן והצבעים",
    "pt": "É assim que suas legendas vão ficar\nVocê pode mudar a fonte e as cores",
    "it": "Ecco come appariranno i sottotitoli\nPuoi cambiare il carattere e i colori",
    "id": "Beginilah tampilan subtitle Anda\nAnda dapat mengubah font dan warna",
}


def sample_text(code: str) -> str:
    """Two-line sample subtitle in ``code`` (English if we have no sample for it)."""
    if not code or code == "auto":
        return SAMPLE_TEXTS["en"]
    if code in SAMPLE_TEXTS:
        return SAMPLE_TEXTS[code]
    base = languages.get(code).code
    return SAMPLE_TEXTS.get(base, SAMPLE_TEXTS["en"])


def language_label(code: str) -> str:
    """'Arabic — العربية' (or just 'English' when both names are the same)."""
    if code == "src":
        return "Original language"
    lang = languages.get(code)
    if lang.native and lang.native != lang.name:
        return f"{lang.name} — {lang.native}"
    return lang.name


def sorted_languages() -> list:
    return sorted(languages.LANGUAGES, key=lambda l: l.name.lower())


# ----------------------------------------------------------------------------- files
def is_audio(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in AUDIO_EXTENSIONS


def is_video(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def is_media(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in MEDIA_EXTENSIONS


def media_filter() -> str:
    """Filter string for QFileDialog."""
    exts = " ".join(f"*{e}" for e in sorted(MEDIA_EXTENSIONS))
    vids = " ".join(f"*{e}" for e in sorted(VIDEO_EXTENSIONS))
    auds = " ".join(f"*{e}" for e in sorted(AUDIO_EXTENSIONS))
    return f"Videos and audio ({exts});;Videos ({vids});;Audio ({auds});;All files (*)"


def collect_media(paths: Iterable[str], max_files: int = 5000) -> tuple[list[str], int]:
    """Expand files and folders into media files.

    Folders are searched recursively (hidden folders and our own ``.lisan`` caches are skipped).
    Returns ``(media_files, skipped_count)``. Order: as given, folder contents sorted by name.
    """
    out: list[str] = []
    seen: set[str] = set()
    skipped = 0

    def add(p: Path) -> None:
        nonlocal skipped
        key = os.path.normcase(str(p.resolve()) if p.exists() else str(p))
        if key in seen:
            return
        if is_media(p):
            seen.add(key)
            out.append(str(p))
        else:
            skipped += 1

    for raw in paths:
        if not raw:
            continue
        p = Path(raw)
        if p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files, key=str.lower):
                    if f.startswith("."):
                        continue
                    fp = Path(root) / f
                    if is_media(fp):
                        add(fp)
                    if len(out) >= max_files:
                        return out, skipped
        elif p.is_file():
            add(p)
        if len(out) >= max_files:
            break
    return out, skipped


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds <= 0:
        return ""
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_time(seconds: float) -> str:
    """0:01:02.345 style timestamp for the review table."""
    if seconds < 0:
        seconds = 0.0
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h}:{m:02d}:{s:02d}.{ms:03d}"


# ----------------------------------------------------------------------------- progress text
STATUS_WAITING = "waiting"
STATUS_RUNNING = "running"
STATUS_REVIEW = "review"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

STATUS_TEXT = {
    STATUS_WAITING: "Waiting",
    STATUS_REVIEW: "Waiting for your review",
    STATUS_DONE: "Done ✓",
    STATUS_FAILED: "Failed ✗",
    STATUS_CANCELLED: "Cancelled",
}


def running_status(stage_name: str, fraction: float) -> str:
    """Queue status while a video is being processed, e.g. 'Transcribing 42%'."""
    name = (stage_name or "Working").strip()
    if fraction > 0:
        return f"{name} {int(fraction * 100)}%"
    return name


def stage_label(video_index: int, video_count: int, stage_name: str, stage_index: int,
                stage_total: int, fraction: float) -> str:
    """'Video 1 of 3 · Translating to Arabic (2/3) · 42%'."""
    parts = [f"Video {video_index + 1} of {video_count}"]
    if stage_name:
        st = stage_name
        if stage_total > 1 and stage_index > 0:
            st += f" ({stage_index}/{stage_total})"
        parts.append(st)
    parts.append(f"{int(max(0.0, min(1.0, fraction)) * 100)}%")
    return " · ".join(parts)


# Transcription is roughly this share of a video's total work.
TRANSCRIBE_WEIGHT = 0.4


def video_fraction(phase: str, stage_index: int, stage_total: int, fraction: float) -> float:
    """Overall 0..1 progress of ONE video from the current phase/stage/fraction."""
    stage_total = max(1, stage_total)
    idx = max(1, min(stage_index, stage_total))
    in_phase = ((idx - 1) + max(0.0, min(1.0, fraction))) / stage_total
    if phase == "transcribe":
        return TRANSCRIBE_WEIGHT * in_phase
    return TRANSCRIBE_WEIGHT + (1 - TRANSCRIBE_WEIGHT) * in_phase


def overall_fraction(done_videos: int, total_videos: int, current_video_fraction: float) -> float:
    if total_videos <= 0:
        return 0.0
    return max(0.0, min(1.0, (done_videos + current_video_fraction) / total_videos))


# ----------------------------------------------------------------------------- validation
@dataclass
class Issue:
    level: str        # "error" (cannot start) | "warning" (user may continue)
    message: str
    key: str = ""


def _is_local_url(url: str) -> bool:
    u = url.lower()
    return any(h in u for h in ("://localhost", "://127.0.0.1", "://0.0.0.0", "://[::1]"))


def validate_job(cfg, videos: list[str], env: Optional[Mapping[str, str]] = None) -> list[Issue]:
    """Friendly checks before a job starts. ``cfg`` is a JobConfig."""
    environ: Mapping[str, str] = os.environ if env is None else env
    issues: list[Issue] = []
    out = cfg.output
    tr = cfg.translation

    if not videos:
        issues.append(Issue("error", "Add at least one video first: drag files onto the window, "
                                     "or click the drop area to browse.", "no_videos"))

    if not (out.write_srt or out.write_vtt or out.write_ass or out.burn or out.embed):
        issues.append(Issue("error", "Choose at least one thing to create under "
                                     "“What do you want to get?” on the Languages & Output tab.",
                            "no_output"))

    targets = list(tr.target_languages)
    translating = tr.backend != "none" and bool(targets)
    if not out.include_source and not translating:
        issues.append(Issue("error", "There is nothing to create: no translation language is "
                                     "selected and “Include subtitles in the original language” is "
                                     "off. Pick a language under “Translate to” or tick that box.",
                            "nothing"))

    if targets and tr.backend == "none":
        issues.append(Issue("warning", "You picked languages under “Translate to”, but the "
                                       "translation engine on the Models tab is set to “No "
                                       "translation”. Only subtitles in the spoken language will "
                                       "be created.", "no_engine"))

    if out.burn:
        if not out.burn_languages:
            issues.append(Issue("error", "Burning subtitles is on, but no “Burn language” is "
                                         "ticked. Choose which language to burn into the video.",
                                "burn_none"))
        allowed = {"src"} | (set(targets) if tr.backend != "none" else set())
        for code in out.burn_languages:
            if code not in allowed:
                issues.append(Issue("error", f"“{language_label(code)}” is ticked under Burn "
                                             f"language but it is not one of the languages you "
                                             f"translate to. Add it under “Translate to”, or "
                                             f"untick it.", "burn_lang"))

    if translating:
        if tr.backend in ("ollama", "openai", "transformers", "nllb") and not tr.model.strip():
            issues.append(Issue("error", "Choose a translation model on the Models tab.",
                                "no_model"))
        if tr.backend == "openai":
            if not tr.base_url.strip():
                issues.append(Issue("error", "Enter the Base URL of your cloud provider on the "
                                             "Models tab (choosing a Provider fills it in).",
                                    "no_base_url"))
            elif (not tr.api_key.strip() and not environ.get("OPENAI_API_KEY")
                  and not _is_local_url(tr.base_url)):
                issues.append(Issue("error", "Enter your API key on the Models tab. You get it "
                                             "from your provider's website.", "no_api_key"))

    if out.burn or out.embed:
        audio = [Path(v).name for v in videos if is_audio(v)]
        if audio:
            shown = ", ".join(audio[:5]) + (f" and {len(audio) - 5} more" if len(audio) > 5 else "")
            issues.append(Issue("warning", "Audio files have no picture, so subtitles can't be "
                                           "burned in or embedded. These files will only get "
                                           f"subtitle files: {shown}.", "audio_only"))
    return issues


def whisper_description(entry: Optional[dict]) -> str:
    if not entry:
        return ("Custom model: any faster-whisper model name, Hugging Face id "
                "(e.g. Systran/faster-whisper-large-v3) or a local model folder.")
    bits = []
    if entry.get("notes"):
        bits.append(entry["notes"])
    if entry.get("vram_gb"):
        bits.append(f"Needs about {entry['vram_gb']:g} GB of GPU memory.")
    if entry.get("speed"):
        bits.append(f"Speed: {entry['speed']}.")
    return " ".join(bits)


def provider_for_url(base_url: str, presets: list[dict]) -> str:
    """Find the OPENAI_PRESETS id whose base URL matches (``custom`` if none does)."""
    norm = base_url.strip().rstrip("/").lower()
    if norm:
        for p in presets:
            if p.get("base_url") and p["base_url"].strip().rstrip("/").lower() == norm:
                return p["id"]
    return "custom" if any(p["id"] == "custom" for p in presets) else (presets[0]["id"] if presets else "")
