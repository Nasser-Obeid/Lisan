"""``python -m lisan`` starts the GUI; ``python -m lisan cli ...`` runs the command-line interface."""
from __future__ import annotations

import importlib.util
import sys


def main(argv: list[str] | None = None) -> int:
    import multiprocessing
    multiprocessing.freeze_support()     # spawned workers in a frozen (PyInstaller) build
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "cli":
        from .cli import main as cli_main
        return cli_main(argv[1:])
    if argv and argv[0] in ("--check", "check", "doctor"):
        from .cli import main as cli_main
        return cli_main(["--check"])
    if importlib.util.find_spec("PySide6") is None:
        msg = ("The Lisan window needs PySide6, which is not installed.\n"
               "  Install it:   pip install PySide6-Essentials   (or re-run the installer)\n"
               "  Or use the command line:   python -m lisan cli VIDEO --to ar,fr\n")
        if sys.stderr is not None:
            print(msg, file=sys.stderr)
        return 1
    from .gui.app import main as gui_main
    rc = gui_main()
    return int(rc or 0)


if __name__ == "__main__":
    sys.exit(main())
