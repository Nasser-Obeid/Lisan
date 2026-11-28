"""GUI-only state (window geometry, last folder, theme...) kept in gui_state.json.

This is deliberately separate from the job settings (settings.json / JobConfig): nothing here
changes what a job produces. No Qt imports.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from ..config import user_config_dir

DEFAULTS: dict[str, Any] = {
    "geometry": "",            # base64 QMainWindow.saveGeometry()
    "window_state": "",        # base64 QMainWindow.saveState()
    "splitter": "",            # base64 QSplitter.saveState()
    "theme": "dark",           # dark | light
    "last_folder": "",         # last folder used in a file dialog
    "custom_output_dir": "",   # remembered even while "Next to each video" is selected
    "tab": 0,                  # last open tab
    "preview_language": "",
    "engine_memory": {},       # backend -> {"model": ..., "base_url": ...}
}


def state_path() -> Path:
    return user_config_dir() / "gui_state.json"


def load_state() -> dict[str, Any]:
    data = copy.deepcopy(DEFAULTS)
    try:
        raw = json.loads(state_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
                    data[k] = v
    except Exception:
        pass
    return data


def save_state(data: dict[str, Any]) -> None:
    try:
        p = state_path()
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass
