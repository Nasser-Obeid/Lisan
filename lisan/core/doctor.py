"""System check ("doctor"): what is installed, what works, and how to fix what doesn't.

Uses importlib.util.find_spec only: it NEVER imports torch (or any other heavy package), so it
is safe and fast in the GUI process.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import sys

from .. import __version__

PACKAGES = [
    # (module, distribution, required_for, severity_if_missing, fix)
    ("faster_whisper", "faster-whisper", "transcription", "fail",
     "Run the installer again, or: pip install faster-whisper"),
    ("ctranslate2", "ctranslate2", "transcription (Whisper engine)", "fail",
     "pip install ctranslate2 (installed together with faster-whisper)"),
    ("requests", "requests", "Ollama / cloud translation", "fail", "pip install requests"),
    ("PySide6", "PySide6", "the graphical interface", "warn",
     "pip install PySide6-Essentials (the command line still works without it)"),
    ("punctuators", "punctuators", "punctuation restoration", "warn",
     "pip install punctuators (without it a simpler pause-based method is used)"),
    ("torch", "torch", "local-model and NLLB translation", "warn",
     "Only needed for the 'Local model' and NLLB engines: re-run the installer with the full option"),
    ("transformers", "transformers", "local-model and NLLB translation", "warn",
     "Only needed for the 'Local model' and NLLB engines: pip install transformers"),
    ("accelerate", "accelerate", "local-model translation", "warn", "pip install accelerate"),
    ("bitsandbytes", "bitsandbytes", "4-bit local models (NVIDIA only)", "warn",
     "pip install bitsandbytes (not needed on macOS)"),
]


def _check(check: str, status: str, detail: str = "", fix: str = "") -> dict:
    return {"check": check, "status": status, "detail": detail, "fix": fix if status != "ok" else ""}


def _pkg_version(module: str, dist: str) -> str | None:
    try:
        if importlib.util.find_spec(module) is None:
            return None
    except (ImportError, ValueError):
        return None
    for name in (dist, module):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return "installed"


def _in_venv() -> bool:
    return (getattr(sys, "base_prefix", sys.prefix) != sys.prefix or bool(os.environ.get("VIRTUAL_ENV"))
            or bool(os.environ.get("CONDA_PREFIX")))


def system_report() -> dict:
    from . import audio, gpu
    checks: list[dict] = []
    info: dict = {
        "lisan": __version__,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "venv": _in_venv(),
    }

    # -------------------------------------------------------------- OS / Python
    checks.append(_check("Operating system", "ok", info["os"]))
    py_ok = sys.version_info >= (3, 10)
    checks.append(_check("Python", "ok" if py_ok else "fail", f"{info['python']} ({sys.executable})",
                         "Lisan needs Python 3.10 or newer. Install a newer Python and re-run the installer."))
    checks.append(_check("Virtual environment", "ok" if info["venv"] else "warn",
                         "active" if info["venv"] else "not in a virtual environment",
                         "Use the run script (it activates Lisan's own environment) so packages don't clash."))

    # -------------------------------------------------------------- GPU
    dev = gpu.detect_devices()
    info["gpus"] = dev["gpus"]
    info["mps"] = dev["mps"]
    if dev["gpus"]:
        for i, g in enumerate(dev["gpus"]):
            st = "ok" if g["total_gb"] >= 6 else "warn"
            checks.append(_check(f"GPU {i}", st, f"{g['name']}: {g['free_gb']:.1f} of {g['total_gb']:.1f} GB "
                                                 "VRAM free",
                                 "Less than 6 GB of VRAM: use Whisper large-v3-turbo and a small "
                                 "translation model (qwen3:4b) or a cloud API."))
        cuda_dirs = gpu.cuda_library_dirs()
        has_cudnn = any("cudnn" in d.lower() for d in cuda_dirs)
        has_cublas = any("cublas" in d.lower() for d in cuda_dirs) or any(
            d.rstrip("/\\").endswith(os.path.join("torch", "lib")) for d in cuda_dirs)
        if sys.platform in ("win32",) or sys.platform.startswith("linux"):
            if has_cudnn and has_cublas:
                checks.append(_check("CUDA libraries (cuBLAS, cuDNN)", "ok", "found in the Python environment"))
            else:
                checks.append(_check("CUDA libraries (cuBLAS, cuDNN)", "warn",
                                     "pip packages nvidia-cublas-cu12 / nvidia-cudnn-cu12 not found",
                                     "If GPU transcription fails, run: pip install nvidia-cublas-cu12 "
                                     "nvidia-cudnn-cu12==9.* (or re-run the installer). See "
                                     "docs/TROUBLESHOOTING.md."))
    elif dev["mps"]:
        checks.append(_check("GPU", "ok", "Apple Silicon (Metal). Whisper runs on the CPU; Ollama uses "
                                          "the GPU."))
    else:
        checks.append(_check("GPU", "warn", "No NVIDIA GPU found (nvidia-smi not available)",
                             "Transcription will run on the CPU (slower). If you have an NVIDIA card, "
                             "install or update its driver from nvidia.com."))

    # -------------------------------------------------------------- ffmpeg
    ff = audio.find_ffmpeg()
    fp = audio.ffprobe_path()
    info["ffmpeg"] = ff or ""
    info["ffprobe"] = fp
    if ff:
        checks.append(_check("ffmpeg", "ok", f"{audio.ffmpeg_version(ff)} ({ff})"))
        libass = audio.has_libass()
        checks.append(_check("ffmpeg subtitle burning (libass)", "ok" if libass else "fail",
                             "available" if libass else "this ffmpeg was built without libass",
                             "Install a full ffmpeg build (e.g. from gyan.dev on Windows, Homebrew on "
                             "macOS) to burn subtitles."))
        encs = audio.encoders()
        nvenc = "h264_nvenc" in encs
        if dev["gpus"]:
            checks.append(_check("NVENC hardware encoder", "ok" if nvenc else "warn",
                                 "available" if nvenc else "not in this ffmpeg build",
                                 "Burning will use the CPU encoder (libx264), which is slower but fine."))
        elif sys.platform == "darwin":
            vt = "h264_videotoolbox" in encs
            checks.append(_check("VideoToolbox hardware encoder", "ok" if vt else "warn",
                                 "available" if vt else "not in this ffmpeg build",
                                 "Burning will use libx264 (slower but fine)."))
        if "libx264" not in encs:
            checks.append(_check("libx264 encoder", "warn", "not in this ffmpeg build",
                                 "Install a full ffmpeg build so burning works without a hardware encoder."))
    else:
        checks.append(_check("ffmpeg", "fail", "not found", audio.FFMPEG_MISSING_MSG))
    checks.append(_check("ffprobe", "ok" if fp else "warn", fp or "not found",
                         "Optional: Lisan reads media info with ffmpeg instead."))

    # -------------------------------------------------------------- packages
    pkgs: dict[str, str | None] = {}
    for module, dist, purpose, severity, fix in PACKAGES:
        v = _pkg_version(module, dist)
        pkgs[module] = v
        if module == "bitsandbytes" and sys.platform == "darwin":
            checks.append(_check(f"{dist}", "ok", "not needed on macOS (Apple GPU uses float16)"))
            continue
        if v:
            checks.append(_check(f"{dist}", "ok", f"{v} - {purpose}"))
        else:
            checks.append(_check(f"{dist}", severity, f"not installed - needed for {purpose}", fix))
    info["packages"] = pkgs

    # -------------------------------------------------------------- Ollama
    ollama_models: list[str] = []
    running = False
    if pkgs.get("requests"):
        try:
            from ..translate import ollama
            running = ollama.is_running(None, timeout=1.5)
            if running:
                ollama_models = ollama.list_models(None, timeout=3.0)
        except Exception:
            running = False
    info["ollama_running"] = running
    info["ollama_models"] = ollama_models
    if running:
        if ollama_models:
            checks.append(_check("Ollama", "ok", "running; models: " + ", ".join(ollama_models[:12])
                                 + (" ..." if len(ollama_models) > 12 else "")))
        else:
            checks.append(_check("Ollama", "warn", "running, but no models are installed",
                                 "Lisan downloads the chosen model on first use, or run: ollama pull qwen3:8b"))
    else:
        checks.append(_check("Ollama", "warn", "not running (needed only for the Ollama engine)",
                             "Install Ollama from https://ollama.com and start the app, or choose "
                             "another translation engine."))

    worst = "ok"
    for c in checks:
        if c["status"] == "fail":
            worst = "fail"
        elif c["status"] == "warn" and worst == "ok":
            worst = "warn"
    return {"system": info, "checks": checks, "overall": worst}


_SYM = {"ok": "[ OK ]", "warn": "[WARN]", "fail": "[FAIL]"}


def format_report(report: dict) -> str:
    info = report.get("system", {})
    lines = [f"Lisan {info.get('lisan', '')} system check",
             f"OS: {info.get('os', '')}   Python: {info.get('python', '')}"
             f"   venv: {'yes' if info.get('venv') else 'no'}", ""]
    for c in report.get("checks", []):
        st = str(c.get("status", "ok"))
        lines.append(f"{_SYM.get(st, '[ ?? ]')} {c.get('check', '')}: {c.get('detail', '')}")
        if st != "ok" and c.get("fix"):
            lines.append(f"         Fix: {c['fix']}")
    overall = report.get("overall", "ok")
    lines.append("")
    lines.append({"ok": "Everything looks good.",
                  "warn": "Lisan can run; see the warnings above for optional improvements.",
                  "fail": "Some required parts are missing; follow the 'Fix' hints above."}.get(overall, ""))
    return "\n".join(lines)
