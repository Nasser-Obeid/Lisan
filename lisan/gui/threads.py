"""Run a function in a background QThread and get the result back on the GUI thread.

Callbacks are always delivered on the thread that created the FuncThread (the GUI thread):
the worker emits private signals that are connected, with an explicit QueuedConnection, to
slots of the FuncThread object itself, which lives in the GUI thread. So callbacks may be
lambdas and may touch widgets.

Threads have no Qt parent; a module-level set keeps them alive until they finish, so closing
a dialog never destroys a running thread.
"""
from __future__ import annotations

import traceback
from typing import Any, Callable, Optional

from PySide6.QtCore import QThread, QTimer, Qt, Signal, Slot

_RUNNING: set["FuncThread"] = set()


class FuncThread(QThread):
    _sig_result = Signal(object)
    _sig_error = Signal(str, object)
    _sig_event = Signal(str, object)

    def __init__(self, fn: Callable[..., Any], on_result: Optional[Callable[[Any], None]] = None,
                 on_error: Optional[Callable[[str, BaseException], None]] = None,
                 on_event: Optional[Callable[[str, Any], None]] = None,
                 pass_emit: bool = False) -> None:
        super().__init__(None)
        self._fn = fn
        self._on_result = on_result
        self._on_error = on_error
        self._on_event = on_event
        self._pass_emit = pass_emit
        q = Qt.ConnectionType.QueuedConnection
        self._sig_result.connect(self._deliver_result, q)
        self._sig_error.connect(self._deliver_error, q)
        self._sig_event.connect(self._deliver_event, q)
        self.finished.connect(self._cleanup, q)

    # worker thread ---------------------------------------------------------------
    def emit_event(self, kind: str, payload: Any = None) -> None:
        self._sig_event.emit(kind, payload)

    def run(self) -> None:  # noqa: D401 - Qt override
        try:
            result = self._fn(self.emit_event) if self._pass_emit else self._fn()
        except BaseException as e:  # report everything, never let a thread die silently
            self._sig_error.emit(traceback.format_exc(), e)
        else:
            self._sig_result.emit(result)

    # GUI thread ------------------------------------------------------------------
    @Slot(object)
    def _deliver_result(self, result: Any) -> None:
        if self._on_result is not None:
            try:
                self._on_result(result)
            except RuntimeError:
                pass  # the receiving widget was closed meanwhile

    @Slot(str, object)
    def _deliver_error(self, tb: str, exc: Any) -> None:
        if self._on_error is not None:
            try:
                self._on_error(tb, exc)
            except RuntimeError:
                pass

    @Slot(str, object)
    def _deliver_event(self, kind: str, payload: Any) -> None:
        if self._on_event is not None:
            try:
                self._on_event(kind, payload)
            except RuntimeError:
                pass

    @Slot()
    def _cleanup(self) -> None:
        self.wait(2000)
        QTimer.singleShot(0, lambda t=self: _RUNNING.discard(t))


def start_thread(fn: Callable[..., Any], on_result: Optional[Callable[[Any], None]] = None,
                 on_error: Optional[Callable[[str, BaseException], None]] = None,
                 on_event: Optional[Callable[[str, Any], None]] = None,
                 pass_emit: bool = False) -> FuncThread:
    """Start ``fn`` in the background. With ``pass_emit`` it is called as ``fn(emit)`` where
    ``emit(kind, payload)`` forwards events to ``on_event`` on the GUI thread."""
    t = FuncThread(fn, on_result, on_error, on_event, pass_emit)
    _RUNNING.add(t)
    t.start()
    return t


def wait_all(timeout_ms: int = 3000) -> None:
    """Wait (bounded) for background helpers before the application quits."""
    for t in list(_RUNNING):
        try:
            if t.isRunning():
                t.wait(timeout_ms)
        except RuntimeError:
            pass
