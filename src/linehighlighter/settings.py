"""Persistent, validated user settings (a small JSON file in the user's data folder).

JSON rather than a database: there is one record, it must survive version
upgrades (unknown keys are ignored, missing keys get defaults), and users
or support staff can read it.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path

STYLES = ("band", "focus", "underline")
SPANS = ("line", "near")
SOURCES = ("eyetrax", "mouse")
COLORS = {"Silver": "#8C9A9E", "Light": "#E9ECEC", "Dark": "#11171B", "Amber": "#FFDC00",
          "Sky": "#5AA9FF", "Mint": "#6BD68A"}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


@dataclass
class Settings:
    # input
    source: str = "eyetrax"
    camera_index: int = 0
    display: str = ""                  # QScreen name; "" = main display
    # highlight
    overlay_visible: bool = True
    style: str = "band"
    span: str = "line"                 # whole line, or just around where you're looking
    color: str = "#8C9A9E"
    opacity: float = 0.35
    padding: float = 3.0               # pt around the text
    radius: float = 5.0                # pt corner radius
    anim_ms: int = 140
    fade_when_unsure: bool = True
    show_gaze_dot: bool = False
    # reading behaviour
    sensitivity: float = 0.5           # steady .. responsive
    smoothing: float = 0.5
    glance_sensitivity: float = 0.5
    drift_correction: bool = True
    # performance
    scan_ms: int = 250
    # startup
    start_on_launch: bool = False
    start_minimized: bool = False
    show_in_dock: bool = False         # macOS: off = menu-bar app (needed over full-screen apps)
    first_run: bool = True

    def clamped(self) -> "Settings":
        s = Settings(**asdict(self))
        s.opacity = _clamp(float(s.opacity), 0.05, 0.9)
        s.padding = _clamp(float(s.padding), 0.0, 20.0)
        s.radius = _clamp(float(s.radius), 0.0, 20.0)
        s.anim_ms = int(_clamp(int(s.anim_ms), 0, 600))
        for k in ("sensitivity", "smoothing", "glance_sensitivity"):
            setattr(s, k, _clamp(float(getattr(s, k)), 0.0, 1.0))
        s.scan_ms = int(_clamp(int(s.scan_ms), 100, 2000))
        s.camera_index = int(_clamp(int(s.camera_index), 0, 9))
        if s.style not in STYLES:
            s.style = "band"
        if s.span not in SPANS:
            s.span = "line"
        if s.source not in SOURCES:
            s.source = "eyetrax"
        if not (isinstance(s.color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", s.color)):
            s.color = "#8C9A9E"
        return s

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        base = cls()
        for f in fields(cls):
            if f.name in data:
                try:
                    cur = getattr(base, f.name)
                    v = data[f.name]
                    setattr(base, f.name, (v if isinstance(v, bool) else bool(v)) if isinstance(cur, bool)
                            else type(cur)(v))
                except (TypeError, ValueError):
                    pass
        return base.clamped()

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            return cls.from_dict(json.loads(Path(path).read_text()))
        except (OSError, ValueError, AttributeError, TypeError):
            return cls()

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.clamped()), indent=2))
        tmp.replace(path)
