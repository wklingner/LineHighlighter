"""Adapter so the original LineTracker can be scored by the same simulator (benchmark only)."""
import importlib.util
import sys
from pathlib import Path

import numpy as np

from linehighlighter.core.reading import ReadingStatus
from linehighlighter.core.states import ReadingState

_root = Path(__file__).resolve().parents[1] / "legacy"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"legacy_{name}", _root / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    src = (_root / f"{name}.py").read_text().replace("from .lines import", "from legacy_lines import")
    exec(compile(src, str(_root / f"{name}.py"), "exec"), mod.__dict__)
    return mod


_lines = _load("lines")
_tracker = _load("tracker")


class OldPipeline:
    def __init__(self):
        self.t = _tracker.LineTracker()
        self.layout = None

    def set_layout(self, layout, shift=None, now=None):
        self.layout = layout
        ls = []
        for l in layout.lines:
            occ = np.ones(int(l.x1 - l.x0) + 1, bool)
            ls.append(_lines.Line(int(l.y0), int(l.y1), int(l.x0), int(l.x1), _lines._signature(occ)))
        self.t.set_lines(ls)

    def engine_lost(self, now):
        return self.status()

    def tick(self, now):
        return self.status()

    def update(self, g):
        self.t.update(g.raw_x, g.raw_y, g.t)
        return self.status()

    def status(self):
        i = self.t.cur
        return ReadingStatus(ReadingState.READING, i, None, 0.0)
