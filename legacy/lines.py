"""Text-line detection on a screenshot.

"Ink" is anything that differs from its row's median colour (the background),
so light and dark themes both work. Rows are grouped into bands; each band is
split into column segments, so side-by-side columns become separate lines.
All sizes are given in points and scaled by `dpr` (Retina = 2.0).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

SIG_BINS = 32


@dataclass(frozen=True)
class Line:
    y0: int
    y1: int
    x0: int
    x1: int
    sig: bytes = b""     # coarse horizontal ink profile; identifies a line across scrolls

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def height(self) -> int:
        return self.y1 - self.y0


def _runs(mask: np.ndarray):
    """[(start, end_exclusive)] for each run of True."""
    if not mask.size:
        return []
    padded = np.concatenate(([False], mask, [False])).astype(np.int8)
    d = np.diff(padded)
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


def _merge(runs, gap):
    out = []
    for s, e in runs:
        if out and s - out[-1][1] <= gap:
            out[-1][1] = e
        else:
            out.append([s, e])
    return out


def _signature(occupancy: np.ndarray) -> bytes:
    edges = np.linspace(0, len(occupancy), SIG_BINS + 1).astype(int)
    return bytes(int(occupancy[a:max(b, a + 1)].any()) for a, b in zip(edges[:-1], edges[1:]))


def sig_distance(a: bytes, b: bytes) -> int:
    if len(a) != len(b):
        return SIG_BINS
    return sum(x != y for x, y in zip(a, b))


def detect_lines(img_bgr, dpr=1.0, min_h_pt=5, max_h_pt=48, ink_frac=0.004,
                 merge_gap_pt=2, column_gap_pt=48, ink_threshold=40):
    """Return a top-to-bottom, left-to-right list of `Line` in image pixels."""
    if img_bgr is None or img_bgr.ndim != 3 or img_bgr.shape[0] < 4:
        return []
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    bg = np.median(gray[:, ::4], axis=1).astype(np.int16)[:, None]
    ink = np.abs(gray.astype(np.int16) - bg) > ink_threshold
    text_rows = ink.mean(axis=1) > ink_frac

    min_h, max_h = int(min_h_pt * dpr), int(max_h_pt * dpr)
    row_gap = max(1, round(merge_gap_pt * dpr))
    col_gap = int(column_gap_pt * dpr)

    lines = []
    for y0, y1 in _merge(_runs(text_rows), row_gap):
        h = y1 - y0
        if not (min_h <= h <= max_h):          # drops images, rules, borders, huge headings
            continue
        col_ink = ink[y0:y1].any(axis=0)
        for x0, x1 in _merge(_runs(col_ink), col_gap):
            x1 -= 1
            if x1 - x0 < 2 * h:                # drops icons / isolated blobs
                continue
            sig = _signature(col_ink[x0:x1 + 1])
            lines.append(Line(y0, y1, x0, x1, sig))
    return sorted(lines, key=lambda l: (round(l.cy / 4), l.x0))
