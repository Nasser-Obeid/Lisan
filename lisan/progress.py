"""Progress reporting and cancellation shared by the pipeline, workers, CLI and GUI.

The pipeline never prints directly. It talks to a ``Reporter``:

    reporter.stage("Transcribing", 2, 6)        # stage name, 1-based index, total stages
    reporter.progress(0.42, "12:01 / 28:30")    # fraction of the CURRENT stage (0..1)
    reporter.log("Loaded model large-v3 (float16) on cuda", "info")   # info | warning | error

``CallbackReporter`` forwards to a function (GUI/CLI). ``QueueReporter`` is used inside
worker subprocesses and pushes events onto a multiprocessing queue; the parent drains the
queue with ``drain_events`` and replays them on its own reporter.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional


class Cancelled(Exception):
    """Raised when the user cancels a job."""


class Reporter:
    def stage(self, name: str, index: int, total: int) -> None: ...
    def progress(self, fraction: float, message: str = "") -> None: ...
    def log(self, message: str, level: str = "info") -> None: ...


class NullReporter(Reporter):
    pass


class PrintReporter(Reporter):
    """Simple console reporter used by the CLI."""

    def __init__(self) -> None:
        self._last = 0.0

    def stage(self, name: str, index: int, total: int) -> None:
        print(f"\n[{index}/{total}] {name}", flush=True)

    def progress(self, fraction: float, message: str = "") -> None:
        now = time.monotonic()
        if now - self._last < 0.25 and fraction < 1.0:
            return
        self._last = now
        print(f"\r      {fraction * 100:5.1f}%  {message[:60]:<60}", end="", flush=True)
        if fraction >= 1.0:
            print(flush=True)

    def log(self, message: str, level: str = "info") -> None:
        prefix = {"warning": "WARNING: ", "error": "ERROR: "}.get(level, "")
        print(f"\n      {prefix}{message}", flush=True)


class CallbackReporter(Reporter):
    """Forwards every event as ``fn(kind, payload_dict)``; kind in {stage, progress, log}."""

    def __init__(self, fn: Callable[[str, dict], None]) -> None:
        self.fn = fn

    def stage(self, name: str, index: int, total: int) -> None:
        self.fn("stage", {"name": name, "index": index, "total": total})

    def progress(self, fraction: float, message: str = "") -> None:
        self.fn("progress", {"fraction": max(0.0, min(1.0, float(fraction))), "message": message})

    def log(self, message: str, level: str = "info") -> None:
        self.fn("log", {"message": message, "level": level})


class QueueReporter(Reporter):
    """Used inside a worker subprocess: events go to a multiprocessing.Queue."""

    def __init__(self, queue: Any) -> None:
        self.q = queue
        self._last = 0.0

    def stage(self, name: str, index: int, total: int) -> None:
        self.q.put(("stage", {"name": name, "index": index, "total": total}))

    def progress(self, fraction: float, message: str = "") -> None:
        now = time.monotonic()
        if now - self._last < 0.1 and fraction < 1.0:   # throttle IPC
            return
        self._last = now
        self.q.put(("progress", {"fraction": float(fraction), "message": message}))

    def log(self, message: str, level: str = "info") -> None:
        self.q.put(("log", {"message": message, "level": level}))


def replay(event: tuple[str, dict], reporter: Reporter) -> None:
    """Replay one (kind, payload) event on ``reporter``. Unknown kinds are ignored."""
    kind, p = event
    if kind == "stage":
        reporter.stage(p["name"], p["index"], p["total"])
    elif kind == "progress":
        reporter.progress(p["fraction"], p.get("message", ""))
    elif kind == "log":
        reporter.log(p["message"], p.get("level", "info"))


class CancelToken:
    """Thread-safe cancel flag. Running child processes register a kill callback."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._killers: list[Callable[[], None]] = []

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            killers = list(self._killers)
        for k in killers:
            try:
                k()
            except Exception:
                pass

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise Cancelled("Cancelled by user")

    def register(self, killer: Callable[[], None]) -> Callable[[], None]:
        """Register a callback that stops a running child (process.kill etc.). Returns an unregister fn."""
        with self._lock:
            self._killers.append(killer)
        if self._event.is_set():
            killer()

        def _unregister() -> None:
            with self._lock:
                if killer in self._killers:
                    self._killers.remove(killer)
        return _unregister


class StageCounter:
    """Helper so the pipeline can number stages without hard-coding totals."""

    def __init__(self, reporter: Reporter, names: list[str]) -> None:
        self.reporter = reporter
        self.names = names
        self.i = 0

    def next(self, name: Optional[str] = None) -> None:
        self.i += 1
        label = name or (self.names[self.i - 1] if self.i - 1 < len(self.names) else "Working")
        self.reporter.stage(label, self.i, max(len(self.names), self.i))
