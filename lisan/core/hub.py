"""Hugging Face model download helper with progress relayed to a Reporter (worker side).

``huggingface_hub`` prints tqdm bars to stderr, which is invisible in the GUI (and None under
pythonw). Instead we run the download in a thread and report the bytes that arrived in the
cache folder.
"""
from __future__ import annotations

import fnmatch
import json
import os
import threading
import time
from pathlib import Path

from ..progress import NullReporter, Reporter


def _is_repo_id(s: str) -> bool:
    return "/" in s and not os.path.exists(s) and not s.startswith((".", "~")) and s.count("/") == 1


def _cache_repo_dir(repo_id: str) -> Path | None:
    try:
        from huggingface_hub import constants  # type: ignore
        base = Path(constants.HF_HUB_CACHE)
    except Exception:
        base = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    return base / ("models--" + repo_id.replace("/", "--"))


def _dir_bytes(d: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(d):
        for f in files:
            try:
                p = os.path.join(root, f)
                if not os.path.islink(p):
                    total += os.path.getsize(p)
            except OSError:
                pass
    return total


def _remote_files(repo_id: str) -> list[tuple[str, int]]:
    try:
        from huggingface_hub import HfApi  # type: ignore
        info = HfApi().model_info(repo_id, files_metadata=True)
        return [(s.rfilename, int(getattr(s, "size", 0) or 0)) for s in (info.siblings or [])]
    except Exception:
        return []


def weight_patterns(files: list[str]) -> list[str]:
    """Prefer safetensors; only fall back to *.bin when the repo has no safetensors."""
    pats = ["*.json", "*.model", "*.txt", "*.tiktoken", "*.jinja", "*.py"]
    if any(f.endswith(".safetensors") for f in files):
        pats.append("*.safetensors")
    else:
        pats.append("*.bin")
    return pats


def snapshot_complete(path: str, required: list[str] | None = None, need_weights: bool = False) -> bool:
    """True if a local snapshot has every required file, every shard named by a
    ``*.index.json`` and (``need_weights``) at least one weight file. An interrupted download
    leaves config.json without all shards: that must count as incomplete so it resumes."""
    p = Path(path)
    if required and not all(any(p.glob(r)) for r in required):
        return False
    for idx in p.glob("*.index.json"):
        try:
            shards = set(json.loads(idx.read_text(encoding="utf-8")).get("weight_map", {}).values())
        except (OSError, ValueError, AttributeError):
            continue
        if not all((p / s).is_file() for s in shards):
            return False
    if need_weights and not any(p.glob("*.safetensors")) and not any(p.glob("*.bin")):
        return False
    return True


def ensure_model(repo_or_path: str, reporter: Reporter | None = None, allow_patterns: list[str] | None = None,
                 required: list[str] | None = None, label: str | None = None,
                 auto_weights: bool = False) -> str:
    """Return a local folder for a HF repo id (downloading it if needed) or the path unchanged.

    If ``huggingface_hub`` is missing, the id is returned unchanged so the library can try itself.
    """
    reporter = reporter or NullReporter()
    if os.path.isdir(repo_or_path) or not _is_repo_id(repo_or_path):
        return repo_or_path
    try:
        from huggingface_hub import snapshot_download  # type: ignore
    except ImportError:
        return repo_or_path
    repo_id = repo_or_path
    name = label or repo_id

    def _complete(path: str) -> bool:
        return snapshot_complete(path, required, auto_weights)

    try:
        local = snapshot_download(repo_id, allow_patterns=allow_patterns, local_files_only=True)
        if local and _complete(local):
            return local
    except Exception:
        pass

    remote = _remote_files(repo_id)
    if auto_weights and allow_patterns is None and remote:
        allow_patterns = weight_patterns([f for f, _ in remote])
    total = 0
    for f, size in remote:
        if allow_patterns is None or any(fnmatch.fnmatch(f, p) for p in allow_patterns):
            total += size
    size_txt = f" ({total / 2**30:.1f} GB)" if total > 2**27 else ""
    reporter.log(f"Downloading model {name}{size_txt} (first run only)...")

    cache_dir = _cache_repo_dir(repo_id)
    start_bytes = _dir_bytes(cache_dir) if cache_dir and cache_dir.exists() else 0
    box: dict = {}

    def _run() -> None:
        try:
            box["path"] = snapshot_download(repo_id, allow_patterns=allow_patterns)
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    last_log = time.monotonic()
    while t.is_alive():
        t.join(1.0)
        if cache_dir is None or not cache_dir.exists():
            continue
        got = max(0, _dir_bytes(cache_dir) - start_bytes)
        if total:
            reporter.progress(min(0.99, got / total), f"Downloading {name}: {got / 2**20:,.0f} / "
                                                       f"{total / 2**20:,.0f} MB")
        else:
            reporter.progress(0.0, f"Downloading {name}: {got / 2**20:,.0f} MB")
        if time.monotonic() - last_log > 30:
            last_log = time.monotonic()
            reporter.log(f"  ... {got / 2**20:,.0f} MB downloaded")
    if "error" in box:
        e = box["error"]
        raise RuntimeError(f"Could not download model '{repo_id}': {e}. Check your internet connection "
                           "and the model name. Gated models need 'huggingface-cli login'.") from e
    reporter.log(f"Downloaded {name}.")
    return box["path"]
