"""Where this copy keeps its data: the repo's data/ folder in a checkout, the user's own app folder when installed."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_FOLDER = "PrintEase 3D"


def installed() -> bool:
    return not (REPO_ROOT / "pyproject.toml").is_file()


def data_dir() -> Path:
    if env := os.environ.get("PRINTHUB_DATA_DIR"):
        return Path(env)
    if not installed():
        return REPO_ROOT / "data"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_FOLDER
