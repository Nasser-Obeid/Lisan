"""Run a model stage in a *spawned* subprocess so all of its (V)RAM is returned to the OS on exit.

    result = run_in_subprocess(transcribe_worker, (wav, cfg_dict), reporter, cancel, "Transcription")

``fn`` must be a top-level function importable by module path. It is called in the child as
``fn(*args, reporter)`` where ``reporter`` is a QueueReporter; its events are replayed on the
parent's reporter. Exceptions in the child come back as ``WorkerError``; a child that dies
without answering (native crash, killed by the OS for memory) also raises ``WorkerError``.
"""
from __future__ import annotations

import importlib
import multiprocessing as mp
import os
import pickle
import queue as queue_mod
import sys
import tempfile
import threading
import time
import traceback
from typing import Any, Callable

from ..progress import CancelToken, Cancelled, QueueReporter, Reporter, replay


class WorkerError(RuntimeError):
    """An error raised inside (or by the death of) a worker subprocess."""

    def __init__(self, message: str, traceback_text: str = "", is_oom: bool = False,
                 exitcode: int | None = None, crashed: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.traceback_text = traceback_text
        self.is_oom = is_oom
        self.exitcode = exitcode
        self.crashed = crashed          # True when the child died without sending a result

    @property
    def native_crash(self) -> bool:
        """A segfault/abort-style death (often CUDA/cuDNN), as opposed to being killed for memory."""
        c = self.exitcode
        if not self.crashed or c is None or self.is_oom:
            return False
        if c < 0:
            return -c in (4, 6, 7, 8, 11)          # SIGILL, SIGABRT, SIGBUS, SIGFPE, SIGSEGV
        return (c & 0xFFFFFFFF) >= 0xC0000000     # Windows NTSTATUS crash codes


# ----------------------------------------------------------------------------- child side
def _setup_stdio(log_path: str | None) -> None:
    """Under pythonw (or a frozen GUI app) stdout/stderr are None: redirect them to a log file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    path = log_path or os.path.join(tempfile.gettempdir(), f"lisan-worker-{os.getpid()}.log")
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        f = open(path, "a", encoding="utf-8", buffering=1, errors="replace")
    except OSError:
        f = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def _resolve(module: str, qualname: str) -> Callable:
    obj: Any = importlib.import_module(module)
    for part in qualname.split("."):
        obj = getattr(obj, part)
    return obj


def _child_main(module: str, qualname: str, fn_obj: Any, args: tuple, q: Any,
                log_path: str | None) -> None:
    exit_code = 0
    try:
        import signal
        try:  # the parent owns Ctrl+C handling and cancels us explicitly
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        except (ValueError, OSError, AttributeError):
            pass
        _setup_stdio(log_path)
        try:
            import faulthandler
            faulthandler.enable(file=sys.stderr)   # native crashes leave a trace in the log
        except Exception:
            pass
        if sys.platform.startswith("linux"):
            os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        reporter = QueueReporter(q)
        try:
            from . import gpu
            gpu.prepare_cuda_env()
            fn = fn_obj if fn_obj is not None else _resolve(module, qualname)
            value = fn(*args, reporter)
            try:
                pickle.dumps(value)
            except Exception as e:   # make an unpicklable result a clear error, not a hang
                raise TypeError(f"worker result is not picklable: {e}") from e
            q.put(("result", value))
        except BaseException as e:  # noqa: BLE001 - everything must reach the parent
            exit_code = 1
            tb = traceback.format_exc()
            try:
                from .gpu import is_oom_error
                oom = is_oom_error(e) or is_oom_error(tb)
            except Exception:
                oom = False
            msg = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            q.put(("error", {"message": msg, "traceback": tb, "is_oom": oom}))
    finally:
        try:
            for s in (sys.stdout, sys.stderr):
                if s is not None:
                    s.flush()
        except Exception:
            pass
        try:
            q.close()
            q.join_thread()        # make sure everything reached the pipe
        except Exception:
            pass
    # Skip interpreter teardown: CUDA/CTranslate2 destructors can hang or crash at exit
    # (notably on Windows). The OS reclaims everything anyway.
    os._exit(exit_code)


# ----------------------------------------------------------------------------- parent side
def _explain_exit(code: int | None, label: str) -> str:
    if code is None:
        return f"{label} stopped responding."
    if code == 0:
        return f"{label} process exited without returning a result."
    ucode = code & 0xFFFFFFFF
    win = {
        0xC0000005: "access violation (native crash, often a CUDA/cuDNN library mismatch)",
        0xC0000409: "native crash (stack buffer overrun), often a cuDNN/cuBLAS DLL mismatch",
        0xC0000135: "a required DLL was not found (CUDA/cuDNN or the Visual C++ runtime)",
        0xC0000017: "out of system memory",
        0xC000001D: "illegal instruction (CPU does not support the instruction set)",
        0xC00000FD: "stack overflow",
    }
    if ucode in win:
        return (f"{label} process crashed (exit code 0x{ucode:08X}: {win[ucode]}). "
                "See docs/TROUBLESHOOTING.md.")
    if code < 0:
        sig = -code
        names = {9: "SIGKILL", 11: "SIGSEGV", 6: "SIGABRT", 7: "SIGBUS", 15: "SIGTERM"}
        name = names.get(sig, f"signal {sig}")
        if sig == 9:
            hint = ("The operating system killed it, usually because the computer ran out of RAM. "
                    "Close other programs or choose a smaller model.")
        elif sig in (11, 7):
            hint = ("This is a native crash, often caused by mismatched CUDA/cuDNN libraries. "
                    "Try device 'cpu' or see docs/TROUBLESHOOTING.md.")
        elif sig == 6:
            hint = "A native library aborted (often a CUDA/cuDNN problem or out of memory)."
        else:
            hint = ""
        return f"{label} process crashed ({name}). {hint}".strip()
    if code == 137:
        return (f"{label} process was killed (exit code 137), usually because the computer ran out "
                "of RAM. Close other programs or choose a smaller model.")
    return f"{label} process exited unexpectedly (exit code {code})."


def run_in_subprocess(fn: Callable, args: tuple, reporter: Reporter, cancel: CancelToken | None,
                      label: str, log_path: str | None = None, poll: float = 0.2) -> Any:
    """Run ``fn(*args, reporter)`` in a spawned process; see the module docstring."""
    cancel = cancel or CancelToken()
    cancel.raise_if_cancelled()
    module = getattr(fn, "__module__", None) or ""
    qualname = getattr(fn, "__qualname__", None) or getattr(fn, "__name__", "")
    fn_obj = None
    if module in ("__main__", "__mp_main__") or "<locals>" in qualname:
        fn_obj = fn   # fall back to pickling the function itself

    if sys.platform.startswith("linux"):
        # LD_LIBRARY_PATH must be set before the child starts (it inherits os.environ). On
        # Windows the child adds its own DLL directories; the GUI process is left untouched.
        try:
            from .gpu import prepare_cuda_env
            prepare_cuda_env()
        except Exception:
            pass
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=_child_main, args=(module, qualname, fn_obj, args, q, log_path),
                       name=f"lisan-{label}", daemon=True)

    stop_lock = threading.Lock()
    stopping = {"done": False}

    def killer() -> None:
        with stop_lock:
            if stopping["done"]:
                return
            stopping["done"] = True
        try:
            if proc.is_alive():
                proc.terminate()
        except Exception:
            return

        def _hard_kill() -> None:
            try:
                proc.join(3.0)
                if proc.is_alive():
                    proc.kill()
            except Exception:
                pass
        threading.Thread(target=_hard_kill, daemon=True).start()

    proc.start()
    unregister = cancel.register(killer)
    have_result = False
    result: Any = None
    error: dict | None = None
    dead_since: float | None = None
    try:
        while True:
            if cancel.cancelled:
                killer()
                raise Cancelled("Cancelled by user")
            try:
                ev = q.get(timeout=poll)
            except queue_mod.Empty:
                if proc.is_alive():
                    continue
                # Child is gone. Give the pipe a moment to deliver anything still in flight.
                if dead_since is None:
                    dead_since = time.monotonic()
                    continue
                if time.monotonic() - dead_since < 1.0:
                    continue
                break
            except (EOFError, OSError):
                break
            kind = ev[0] if isinstance(ev, tuple) and ev else None
            if kind == "result":
                have_result, result = True, ev[1]
                break
            if kind == "error":
                error = ev[1]
                break
            try:
                replay(ev, reporter)
            except Exception:
                pass

        if error is not None:
            raise WorkerError(error.get("message", "worker failed"), error.get("traceback", ""),
                              bool(error.get("is_oom")), exitcode=None)
        if have_result:
            return result
        if cancel.cancelled:
            raise Cancelled("Cancelled by user")
        proc.join(2.0)
        code = proc.exitcode
        msg = _explain_exit(code, label)
        oom = code in (-9, 137) or (code is not None and (code & 0xFFFFFFFF) == 0xC0000017)
        raise WorkerError(msg, "", is_oom=oom, exitcode=code, crashed=True)
    finally:
        unregister()
        try:
            proc.join(5.0 if (have_result or error is not None) else 0.5)
        except Exception:
            pass
        if proc.is_alive():
            with stop_lock:
                stopping["done"] = False
            killer()
            try:
                proc.join(4.0)
            except Exception:
                pass
        try:
            q.close()
            q.cancel_join_thread()
        except Exception:
            pass
        try:
            proc.close()
        except Exception:
            pass
