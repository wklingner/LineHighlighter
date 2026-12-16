"""Deciding whether the screen changed, and whether that change was a scroll.

Re-detecting text on an unchanged screen is wasted work, and after a scroll
we want to know *exactly* how far the text moved so the reading position can
move with it (rather than being re-guessed from noisy gaze).

* Change test: compare small greyscale thumbnails; ignore tiny changes such
  as a blinking caret or a clock.
* Scroll test: phase correlation between thumbnails gives the dominant
  translation; we accept it as a scroll only if shifting the old thumbnail
  by that amount explains most of the difference.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

THUMB_W = 480


@dataclass(frozen=True)
class Change:
    changed: bool
    scroll_dx: float = 0.0       # in full-resolution capture pixels
    scroll_dy: float = 0.0
    is_scroll: bool = False
    fraction: float = 0.0        # share of thumbnail pixels that changed


class ChangeDetector:
    def __init__(self, min_fraction: float = 0.0015, pixel_delta: int = 14):
        self.min_fraction = min_fraction
        self.pixel_delta = pixel_delta
        self._prev: np.ndarray | None = None
        self._scale = 1.0
        self._win = None

    def reset(self):
        self._prev = None

    def _thumb(self, img_bgr):
        h, w = img_bgr.shape[:2]
        tw = min(THUMB_W, w)
        self._scale = w / tw
        th = max(8, round(h / self._scale))
        g = img_bgr if img_bgr.ndim == 2 else cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (tw, th), interpolation=cv2.INTER_AREA)

    def update(self, img_bgr: np.ndarray) -> Change:
        cur = self._thumb(img_bgr)
        prev, self._prev = self._prev, cur
        if prev is None or prev.shape != cur.shape:
            return Change(True, fraction=1.0)
        diff = cv2.absdiff(prev, cur)
        frac = float(np.count_nonzero(diff > self.pixel_delta)) / diff.size
        if frac < self.min_fraction:
            self._prev = prev               # keep the reference: tiny changes can accumulate
            return Change(False, fraction=frac)
        dx, dy, ok = self._estimate_shift(prev, cur, frac)
        return Change(True, dx * self._scale, dy * self._scale, ok, frac)

    def _estimate_shift(self, prev, cur, frac):
        a, b = prev.astype(np.float32), cur.astype(np.float32)
        if self._win is None or self._win.shape[::-1] != a.shape[::-1]:
            self._win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
        (dx, dy), resp = cv2.phaseCorrelate(a, b, self._win)
        if resp < 0.05 or (abs(dy) < 0.5 and abs(dx) < 0.5):
            return 0.0, 0.0, False
        m = np.float32([[1, 0, dx], [0, 1, dy]])
        moved = cv2.warpAffine(prev, m, prev.shape[::-1], borderMode=cv2.BORDER_REPLICATE)
        # compare only where both images have content after the shift
        h, w = prev.shape
        ys = slice(int(max(0, dy)) + 1, int(h + min(0, dy)) - 1)
        xs = slice(int(max(0, dx)) + 1, int(w + min(0, dx)) - 1)
        if ys.stop - ys.start < 8 or xs.stop - xs.start < 8:
            return dx, dy, False
        before = np.count_nonzero(cv2.absdiff(prev[ys, xs], cur[ys, xs]) > self.pixel_delta)
        after = np.count_nonzero(cv2.absdiff(moved[ys, xs], cur[ys, xs]) > self.pixel_delta)
        return dx, dy, after < 0.45 * max(1, before)
