"""Display selection and screen capture."""
from __future__ import annotations

import threading

import numpy as np


def pick_screen(app, name: str):
    """The QScreen called `name`, else the primary screen."""
    for s in app.screens():
        if s.name() == name:
            return s
    return app.primaryScreen()


def match_mss_monitor(monitors, geo, dpr) -> int:
    """Index in mss.monitors (1-based) of the monitor showing a Qt screen.

    mss reports macOS monitors in points (same as Qt) but Windows monitors in
    physical pixels, so compare against both and take the best match."""
    best, best_d = 1, float("inf")
    for i, m in enumerate(monitors[1:], start=1):
        for s in (1.0, dpr):
            d = (abs(m["left"] - geo[0] * s) + abs(m["top"] - geo[1] * s)
                 + abs(m["width"] - geo[2] * s) + abs(m["height"] - geo[3] * s))
            if d < best_d:
                best, best_d = i, d
    return best


class MssGrabber:
    """Grabs one display. mss handles are thread-local, so they are created lazily per thread."""

    def __init__(self, geo=(0, 0, 0, 0), dpr=1.0):
        self.geo, self.dpr = geo, dpr
        self._local = threading.local()

    def __call__(self) -> np.ndarray:
        import mss
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = self._local.sct = mss.mss()
        idx = match_mss_monitor(sct.monitors, self.geo, self.dpr) if self.geo[2] else 1
        shot = np.asarray(sct.grab(sct.monitors[idx]))
        return np.ascontiguousarray(shot[:, :, :3])       # BGRA -> BGR
