"""Turns noisy gaze samples into a stable 'current line'.

Webcam gaze error is often larger than the line spacing, so we never snap to
the nearest line on every frame. A new line must be clearly closer than the
current one (margin) and stay closest for a dwell time (short for the next
line down, longer for jumps and back-tracks).

Layout changes (scroll, reflow) are detected by matching the current line's
signature across rescans; when it moved, hysteresis is bypassed and the line
under the gaze is adopted immediately.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from .lines import Line, sig_distance

SIG_TOLERANCE = 3        # max differing signature bins for "same line"
SAME_POS_PX = 2          # y movement tolerated before we call it a scroll
X_WEIGHT = 0.5           # cost per pixel the gaze is horizontally outside a line


def lerp(a, b, t):
    return a + (b - a) * t


class LineTracker:
    def __init__(self, window=15, sensitivity=0.5):
        self.lines: list[Line] = []
        self.cur: int | None = None
        self.ys = deque(maxlen=window)
        self.xs = deque(maxlen=window)
        self.pending: int | None = None
        self.pending_since = 0.0
        self.configure(sensitivity)

    def configure(self, sensitivity: float):
        """0 = steady (slow, sticky) .. 1 = responsive (fast, jumpier)."""
        s = min(1.0, max(0.0, sensitivity))
        self.dwell_next = lerp(0.60, 0.15, s)
        self.dwell_other = lerp(1.20, 0.35, s)
        self.margin = lerp(0.50, 0.90, s)

    # -- geometry ---------------------------------------------------------
    def _cost(self, i, x, y):
        ln = self.lines[i]
        return abs(ln.cy - y) + X_WEIGHT * max(0.0, ln.x0 - x, x - ln.x1)

    def _nearest(self):
        if not self.lines or not self.ys:
            return None
        x, y = float(np.median(self.xs)), float(np.median(self.ys))
        return min(range(len(self.lines)), key=lambda i: self._cost(i, x, y))

    @property
    def current_line(self) -> Line | None:
        return self.lines[self.cur] if self.cur is not None and self.cur < len(self.lines) else None

    # -- inputs -----------------------------------------------------------
    def set_lines(self, lines) -> bool:
        """Install a fresh scan. Returns True if the layout moved (scroll/reflow)."""
        old = self.current_line
        self.lines = list(lines)
        self.pending = None
        if not self.lines:
            self.cur = None
            return old is not None
        if old is None:
            self.cur = self._nearest()
            return False

        matches = [i for i, l in enumerate(self.lines)
                   if sig_distance(l.sig, old.sig) <= SIG_TOLERANCE
                   and abs(l.height - old.height) <= 2 and abs(l.x0 - old.x0) <= 4]
        if matches:
            best = min(matches, key=lambda i: abs(self.lines[i].cy - old.cy))
            if abs(self.lines[best].cy - old.cy) <= SAME_POS_PX:
                self.cur = best                 # nothing moved: keep position
                return False
        self.cur = self._nearest()              # scrolled / reflowed: re-acquire from gaze
        return True

    def update(self, x, y, now) -> Line | None:
        self.xs.append(x)
        self.ys.append(y)
        if not self.lines:
            return None
        xm, ym = float(np.median(self.xs)), float(np.median(self.ys))
        cand = min(range(len(self.lines)), key=lambda i: self._cost(i, xm, ym))

        if self.cur is None or self.cur >= len(self.lines):
            self.cur = cand
            return self.current_line
        if cand == self.cur:
            self.pending = None
            return self.current_line

        if self._cost(cand, xm, ym) > self.margin * self._cost(self.cur, xm, ym):
            self.pending = None                  # not clearly closer: hold
            return self.current_line

        if self.pending != cand:
            self.pending, self.pending_since = cand, now
        cur_line, cand_line = self.lines[self.cur], self.lines[cand]
        is_next = cand_line.cy > cur_line.cy and abs(cand_line.x0 - cur_line.x0) < 0.5 * max(
            1, cur_line.x1 - cur_line.x0) and cand == self.cur + 1
        need = self.dwell_next if is_next else self.dwell_other
        if now - self.pending_since >= need:
            self.cur, self.pending = cand, None
        return self.current_line

    def clear_gaze(self):
        self.xs.clear()
        self.ys.clear()
        self.pending = None
