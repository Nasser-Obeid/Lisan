"""GPU detection, VRAM queries, CUDA library path setup and out-of-memory detection.

Safe to import from the GUI process: torch is never imported here. ``free_vram_gb`` only
uses torch when a worker has already imported it.
"""
from __future__ import annotations

import gc
import glob
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Keep os.add_dll_directory handles alive for the life of the process (Windows).
_DLL_HANDLES: list[Any] = []
_PREPARED = False


def no_window_kwargs() -> dict:
    """Extra subprocess kwargs so no console window flashes when launched from the GUI (Windows)."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


# ----------------------------------------------------------------------------- nvidia-smi
def nvidia_smi_path() -> str | None:
    p = shutil.which("nvidia-smi")
    if p:
        return p
    if sys.platform == "win32":
        for cand in (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
                     Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation"
                     / "NVSMI" / "nvidia-smi.exe"):
            if cand.is_file():
                return str(cand)
    return None


def _query_nvidia_smi() -> list[dict] | None:
    """Returns one dict per GPU, or None when nvidia-smi is missing or fails."""
    exe = nvidia_smi_path()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,memory.free",
                            "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=8, **no_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    gpus = []
    for line in r.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            total = float(parts[-2]) / 1024.0
            free = float(parts[-1]) / 1024.0
        except ValueError:
            continue
        gpus.append({"name": ",".join(parts[:-2]), "total_gb": round(total, 2), "free_gb": round(free, 2)})
    return gpus


def _mps_possible() -> bool:
    return sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")


def detect_devices() -> dict:
    """{"cuda": bool, "gpus": [{"name", "total_gb", "free_gb"}], "mps": bool}. Never imports torch."""
    gpus = _query_nvidia_smi() or []
    return {"cuda": bool(gpus), "gpus": gpus, "mps": _mps_possible()}


def free_vram_gb(device_index: int = 0) -> float | None:
    """Free VRAM of a CUDA device in GiB, or None if unknown / no NVIDIA GPU.

    Uses ``torch.cuda.mem_get_info`` only if torch is already imported (inside a worker),
    because importing torch just for this would create a CUDA context and waste VRAM.
    """
    torch = sys.modules.get("torch")
    if torch is not None:
        try:
            if torch.cuda.is_available():
                free, _total = torch.cuda.mem_get_info(device_index)
                return free / 2 ** 30
        except Exception:
            pass
    gpus = _query_nvidia_smi()
    if gpus and device_index < len(gpus):
        return float(gpus[device_index]["free_gb"])
    return None


# ----------------------------------------------------------------------------- CUDA libs
def _package_dirs(name: str) -> list[Path]:
    """Directories of an installed (namespace) package without importing it."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return []
    if spec is None:
        return []
    out: list[Path] = []
    if spec.submodule_search_locations:
        out.extend(Path(p) for p in spec.submodule_search_locations)
    elif spec.origin:
        out.append(Path(spec.origin).parent)
    return [p for p in out if p.is_dir()]


def cuda_library_dirs() -> list[str]:
    """Folders that contain pip-installed CUDA libraries (cuBLAS, cuDNN...) and torch's libs."""
    dirs: list[str] = []
    sub = "bin" if sys.platform == "win32" else "lib"
    for base in _package_dirs("nvidia"):
        for d in sorted(glob.glob(str(base / "*" / sub))):
            if os.path.isdir(d):
                dirs.append(d)
    for base in _package_dirs("torch"):
        d = base / "lib"
        if d.is_dir():
            dirs.append(str(d))
    if sys.platform == "win32":
        for base in _package_dirs("ctranslate2"):
            dirs.append(str(base))
    seen, uniq = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            uniq.append(d)
    return uniq


def prepare_cuda_env() -> list[str]:
    """Make cuBLAS/cuDNN findable for CTranslate2 and friends. Idempotent; returns the dirs added.

    Windows: os.add_dll_directory + PATH (affects this process; call it inside the worker).
    Linux: prepends to LD_LIBRARY_PATH in os.environ. The dynamic loader reads it at process
    start, so call this in the parent BEFORE spawning workers (children inherit it).
    """
    global _PREPARED
    dirs = cuda_library_dirs()
    if not dirs:
        _PREPARED = True
        return []
    if sys.platform == "win32":
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        new = [d for d in dirs if d not in path_parts]
        if new:
            os.environ["PATH"] = os.pathsep.join(new + path_parts)
        if not _PREPARED and hasattr(os, "add_dll_directory"):
            for d in dirs:
                try:
                    _DLL_HANDLES.append(os.add_dll_directory(d))
                except OSError:
                    pass
    elif sys.platform.startswith("linux"):
        cur = [p for p in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep) if p]
        new = [d for d in dirs if d not in cur]
        if new:
            os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(new + cur)
    _PREPARED = True
    return dirs


# ----------------------------------------------------------------------------- errors
_OOM_PATTERNS = ("out of memory", "cuda_error_out_of_memory", "outofmemoryerror",
                 "cublas_status_alloc_failed", "cudaerrormemoryallocation")

_CUDA_LIB_PATTERNS = (
    "cudnn", "cublas", "libcudart", "cudart64", "libcuda.so", "nvcuda.dll",
    "could not load library", "cannot open shared object file", "is not found or cannot be loaded",
    "unable to load any of", "cannot load symbol", "cuda driver version is insufficient",
    "no cuda-capable device", "not compiled with cuda support", "cuda failed with error",
    "cuda error: no kernel image", "no kernel image is available",
    "found no nvidia driver", "cuda_error_no_device", "cuda initialization",
)


def _text_of(exc_or_text: Any) -> str:
    if isinstance(exc_or_text, BaseException):
        return f"{type(exc_or_text).__name__}: {exc_or_text}"
    return str(exc_or_text or "")


def is_oom_error(exc_or_text: Any) -> bool:
    """True if an exception (or its text) is a GPU out-of-memory error."""
    t = _text_of(exc_or_text).lower()
    return any(p in t for p in _OOM_PATTERNS)


def is_cuda_lib_error(exc_or_text: Any) -> bool:
    """True if the error says a CUDA library/driver could not be loaded or used."""
    t = _text_of(exc_or_text).lower()
    if is_oom_error(t):
        return False
    return any(p in t for p in _CUDA_LIB_PATTERNS)


def describe_cuda_lib_error(exc_or_text: Any) -> str:
    t = _text_of(exc_or_text).lower()
    if "cudnn" in t:
        what = "cuDNN not found"
    elif "cublas" in t:
        what = "cuBLAS not found"
    elif "driver" in t:
        what = "The NVIDIA driver is missing or too old"
    elif "no cuda-capable device" in t or "no_device" in t:
        what = "No usable NVIDIA GPU"
    else:
        what = "A CUDA library could not be loaded"
    return what


def release_memory() -> None:
    """gc + torch.cuda.empty_cache + ipc_collect when torch is loaded."""
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is None:
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            try:
                torch.cuda.ipc_collect()
            except Exception:
                pass
        mps = getattr(torch, "mps", None)
        if mps is not None and hasattr(mps, "empty_cache") and torch.backends.mps.is_available():
            mps.empty_cache()
    except Exception:
        pass


def params_from_name(name: str) -> float | None:
    """'Qwen/Qwen3-14B' -> 14.0, 'aya-expanse-8b' -> 8.0, 'nllb-200-distilled-600M' -> 0.6."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*([bm])(?![a-z])", name.lower().split("/")[-1])
    if not m:
        return None
    v = float(m.group(1))
    return v / 1000.0 if m.group(2) == "m" else v
