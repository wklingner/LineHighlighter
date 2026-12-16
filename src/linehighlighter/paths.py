"""Per-user storage locations (no third-party dependency)."""
import os
import sys
from pathlib import Path

APP = "LineHighlighter"


def data_dir() -> Path:
    override = os.environ.get("LINEHIGHLIGHTER_HOME")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP


def settings_path() -> Path:
    return data_dir() / "settings.json"


def calibration_path(screen_name: str = "") -> Path:
    safe = "".join(c if c.isalnum() else "_" for c in screen_name)[:40] or "main"
    return data_dir() / f"calibration_{safe}.pkl"


def log_dir() -> Path:
    return data_dir() / "logs"
