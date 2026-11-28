"""GUI entry point: ``main() -> int``.

Creates the QApplication (Fusion style, theme, icon), installs a global exception hook that
shows unexpected errors in a dialog and appends them to ``user_config_dir()/crash.log``
(important under pythonw, where there is no console), then shows MainWindow. File paths on the
command line are added to the queue, so "Open with" and dropping files on a shortcut work.
"""
from __future__ import annotations

import datetime
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_ID, APP_NAME, __version__
from ..config import user_config_dir

_relay: Optional["_CrashRelay"] = None
_fault_file = None


def crash_log_path() -> Path:
    return user_config_dir() / "crash.log"


def _write_crash_log(text: str) -> None:
    try:
        with open(crash_log_path(), "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.datetime.now().isoformat(timespec='seconds')} "
                    f"{APP_NAME} {__version__} =====\n{text}\n")
    except Exception:
        pass


class _CrashRelay(QObject):
    """Lives in the GUI thread. Errors from any thread are relayed here through a signal."""

    crashed = Signal(str, str)
    _showing = False

    def __init__(self) -> None:
        super().__init__()
        self.crashed.connect(self._show, Qt.ConnectionType.QueuedConnection)

    @Slot(str, str)
    def _show(self, summary: str, details: str) -> None:
        if _CrashRelay._showing:
            return
        _CrashRelay._showing = True
        try:
            parent = QApplication.activeWindow()
            box = QMessageBox(QMessageBox.Icon.Critical, f"{APP_NAME} - unexpected error",
                              "Something went wrong, but Lisan is still running.\n\n"
                              f"{summary}\n\nThe details were saved to:\n{crash_log_path()}\n\n"
                              "If this keeps happening, please use Help > Report a problem and "
                              "include the details.", parent=parent)
            box.setDetailedText(details)
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
            box.exec()
        except Exception:
            pass
        finally:
            _CrashRelay._showing = False


def _excepthook(exc_type, exc, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    details = "".join(traceback.format_exception(exc_type, exc, tb))
    _write_crash_log(details)
    try:
        if sys.stderr is not None:
            sys.stderr.write(details)
    except Exception:
        pass
    if _relay is not None:
        try:
            _relay.crashed.emit(f"{exc_type.__name__}: {exc}", details)
        except Exception:
            pass


def _thread_excepthook(args) -> None:
    if args.exc_type is SystemExit:
        return
    _excepthook(args.exc_type, args.exc_value, args.exc_traceback)


def install_exception_hooks() -> None:
    global _relay, _fault_file
    _relay = _CrashRelay()
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    try:  # also capture hard crashes (segfaults in native libraries)
        import faulthandler
        _fault_file = open(crash_log_path(), "a", encoding="utf-8")
        faulthandler.enable(_fault_file)
    except Exception:
        pass


def _fix_std_streams() -> None:
    """Under pythonw stdout/stderr are None; give libraries somewhere harmless to write."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            except Exception:
                pass


def _paths_from_argv(argv: list[str]) -> list[str]:
    out = []
    for a in argv:
        if not a or a.startswith("-"):
            continue
        if os.path.exists(a):
            out.append(os.path.abspath(a))
    return out


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _fix_std_streams()

    try:  # CUDA DLL / library paths must be set before any worker is spawned
        from ..core.gpu import prepare_cuda_env
        prepare_cuda_env()
    except Exception as e:  # noqa: BLE001
        _write_crash_log(f"prepare_cuda_env failed (continuing): {e!r}")

    if sys.platform == "win32":
        try:  # own taskbar group + icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_ID}.desktop.app")
        except Exception:
            pass

    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass

    app = QApplication.instance() or QApplication(argv)
    app.setOrganizationName(APP_NAME)
    app.setOrganizationDomain("lisan.app")
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    try:
        app.setDesktopFileName(APP_ID)
    except Exception:
        pass

    install_exception_hooks()

    from . import theme
    from .icons import app_icon
    from .main_window import MainWindow
    from .state import load_state

    state = load_state()
    theme.apply_theme(app, state.get("theme", "dark"))
    app.setWindowIcon(app_icon())

    window = MainWindow(state)
    window.show()
    paths = _paths_from_argv(argv[1:])
    if paths:
        window.add_paths(paths)
    rc = int(app.exec())
    # A worker thread can still be blocked after closeEvent's bounded wait (e.g. inside a long
    # Ollama request or model download, which the cancel token cannot interrupt). Letting Python
    # tear down a running QThread aborts the process ("QThread: Destroyed while thread is still
    # running"), so leave at once instead. Settings were already saved in closeEvent.
    try:
        from .threads import _RUNNING
        runner = getattr(window, "_runner", None)
        busy = (runner is not None and runner.isRunning()) or any(t.isRunning() for t in list(_RUNNING))
    except Exception:  # noqa: BLE001
        busy = False
    if busy:
        for s in (sys.stdout, sys.stderr):
            try:
                s.flush()
            except Exception:
                pass
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
