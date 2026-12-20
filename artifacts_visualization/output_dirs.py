"""Where generated charts and exports are written.

The desktop runtime points CAUSLY_OUTPUT_DIR at the app data folder, so files survive restarts
and live next to the artifact records. A frozen (PyInstaller onefile) build unpacks the code
into a temp folder that is deleted on exit, so the package folder must never be used there.
Without the variable (library use, scripts) the repo root is used, as before.
"""
from __future__ import annotations

import os
from pathlib import Path

ENV_OUTPUT_DIR = "CAUSLY_OUTPUT_DIR"
_REPO_ROOT = Path(__file__).resolve().parent.parent


def output_root() -> Path:
    override = os.environ.get(ENV_OUTPUT_DIR)
    return Path(override) if override else _REPO_ROOT


def charts_dir() -> Path:
    return output_root() / "charts"


def exports_dir() -> Path:
    path = output_root() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path
