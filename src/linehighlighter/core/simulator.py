"""Synthetic readers: realistic gaze data with known ground truth.

Used by the test-suite, by the tuning/benchmark tool, and by the app's
"Simulated reader" demo source. The model follows the eye-movement
literature on reading: fixations of ~225 ms, forward saccades of ~8
characters, ~10% regressions, return sweeps that undershoot the next line's
start and get corrected. On top of the true eye position we add webcam-like
measurement error: white jitter, slowly wandering correlated error, a fixed
calibration offset, rare wild outliers, dropped frames and blinks.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .gaze_filter import GazeSample
from .geometry import Box, Layout, TextLine


@dataclass
class Noise:
    sigma: float = 35.0            # white jitter, px
    drift_sigma: float = 20.0      # slowly wandering error, px (head pose etc.)
    drift_rho: float = 0.995       # per sample at 30 Hz: ~7 s time constant
    offset: tuple[float, float] = (0.0, 0.0)
    outlier_rate: float = 0.03
    drop_rate: float = 0.02
    blink_every_s: float = 4.0
    left_extra: float = 0.0        # extra jitter/offset toward the left edge (px at x=0)


@dataclass
class Document:
    """A tall page of lines in document coordinates, viewed through a window."""
    n_lines: int = 60
    line_h: float = 18.0
    pitch: float = 30.0
    x0: float = 120.0
    x1: float = 1150.0
    top: float = 80.0
    para_every: int = 6
    screen_w: int = 1280
    screen_h: int = 800
    offset: float = 0.0            # scroll position
    seed: int = 1
    lines: list[Box] = field(default_factory=list)
    paras: list[int] = field(default_factory=list)

    def __post_init__(self):
        rnd = random.Random(self.seed)
        y, p = self.top, 0
        for i in range(self.n_lines):
            last = (i + 1) % self.para_every == 0
            right = self.x1 - (rnd.uniform(0.2, 0.6) * (self.x1 - self.x0) if last else rnd.uniform(0, 30))
            self.lines.append(Box(self.x0, y, right, y + self.line_h))
            self.paras.append(p)
            y += self.pitch
            if last:
                y += self.pitch
                p += 1

    def visible(self) -> tuple[Layout, list[int]]:
        """Layout of visible lines plus the doc-line index of each."""
        out, idx = [], []
        for i, b in enumerate(self.lines):
            sb = b.shifted(0, -self.offset)
            if sb.y0 >= 0 and sb.y1 <= self.screen_h:
                out.append(TextLine(sb, (), self.paras[i], 0))
                idx.append(i)
        return Layout(out, self.screen_w, self.screen_h), idx


@dataclass
class SimEvent:
    t: float
    sample: GazeSample | None = None
    truth: int | None = None            # doc line being read (None = not reading)
    layout: Layout | None = None
    shift: tuple[float, float] | None = None
    doc_index: list[int] | None = None  # visible index -> doc line, when layout given
    face_lost: bool = False


class Reader:
    def __init__(self, doc: Document | None = None, noise: Noise | None = None, hz: float = 30.0, seed: int = 0):
        self.doc = doc or Document()
        self.noise = noise or Noise()
        self.hz = hz
        self.rnd = random.Random(seed)
        self.t = 0.0
        self.events: list[SimEvent] = []
        self._drift = [0.0, 0.0]
        self._next_blink = self.rnd.expovariate(1 / self.noise.blink_every_s) if self.noise.blink_every_s else 1e9
        self.line = 0
        self.eye = (self.doc.lines[0].x0, self._ly(0))
        lay, idx = self.doc.visible()
        self.events.append(SimEvent(0.0, layout=lay, doc_index=idx))

    # ------------------------------------------------------------ helpers
    def _ly(self, i):
        return self.doc.lines[i].cy - self.doc.offset

    def _emit(self, x, y, truth, duration):
        n = max(1, int(round(duration * self.hz)))
        nz = self.noise
        for _ in range(n):
            self.t += 1.0 / self.hz
            self._drift = [nz.drift_rho * d + math.sqrt(1 - nz.drift_rho ** 2) * self.rnd.gauss(0, nz.drift_sigma)
                           for d in self._drift]
            if self.t >= self._next_blink:
                self._next_blink = self.t + self.rnd.expovariate(1 / nz.blink_every_s)
                self._blink_until = self.t + 0.12
            if getattr(self, "_blink_until", 0) > self.t or self.rnd.random() < nz.drop_rate:
                self.events.append(SimEvent(self.t, None, truth))
                continue
            if self.rnd.random() < nz.outlier_rate:
                gx = self.rnd.uniform(0, self.doc.screen_w)
                gy = self.rnd.uniform(0, self.doc.screen_h)
            else:
                # webcam trackers are often worse toward one side of the screen
                side = max(0.0, 1.0 - x / (0.6 * self.doc.screen_w)) * nz.left_extra
                sig = nz.sigma + side
                gx = x + nz.offset[0] + self._drift[0] + self.rnd.gauss(0, sig)
                gy = y + nz.offset[1] + self._drift[1] + 0.7 * side + self.rnd.gauss(0, sig)
            self.events.append(SimEvent(self.t, GazeSample(self.t, gx, gy), truth))

    def _saccade(self, x, y, truth):
        x0, y0 = self.eye
        d = math.hypot(x - x0, y - y0)
        steps = max(1, int(round((0.02 + d / 20000.0) * self.hz)))
        for k in range(1, steps + 1):
            a = k / steps
            self._emit(x0 + (x - x0) * a, y0 + (y - y0) * a, truth, 1.0 / self.hz)
        self.eye = (x, y)

    def _fixate(self, x, y, truth, dur=None):
        dur = dur if dur is not None else min(0.6, max(0.1, self.rnd.gauss(0.225, 0.06)))
        self.eye = (x, y)
        self._emit(x, y, truth, dur)

    # ------------------------------------------------------------ actions
    def read_lines(self, n: int):
        for _ in range(n):
            self.read_line()
            if self.line + 1 >= len(self.doc.lines):
                break
            self.line += 1
        return self

    def read_line(self):
        i = self.line
        b = self.doc.lines[i]
        char = 0.55 * self.doc.line_h
        y = lambda: self._ly(i) + self.rnd.gauss(0, 0.15 * self.doc.line_h)  # noqa: E731
        x = b.x0 + self.rnd.uniform(1, 6) * char            # return-sweep undershoot
        self._saccade(x, y(), i)
        while x < b.x1 - 2 * char:
            self._fixate(x, y(), i)
            if self.rnd.random() < 0.1:
                x = max(b.x0, x - self.rnd.uniform(2, 6) * char)
            else:
                x += max(2, self.rnd.gauss(8, 2.5)) * char
            x = min(x, b.x1 - char)
            self._saccade(x, y(), i)
        self._fixate(x, y(), i)
        return self

    def pause(self, seconds: float):
        x, y = self.eye
        self._fixate(x, y, self.line, seconds)
        return self

    def glance_away(self, seconds: float, where="offscreen"):
        if where == "offscreen":
            tx, ty = self.doc.screen_w + 400, self.doc.screen_h * 0.5
        else:   # somewhere on screen with no text (e.g. a corner)
            tx, ty = self.doc.screen_w - 30, 20
        back = self.eye
        self._saccade(tx, ty, None)
        self._fixate(tx, ty, None, seconds)
        self.eye = back
        self._saccade(*back, self.line)
        return self

    def lose_tracking(self, seconds: float):
        n = int(seconds * self.hz)
        for _ in range(n):
            self.t += 1.0 / self.hz
            self.events.append(SimEvent(self.t, None, self.line, face_lost=True))
        return self

    def jump_to(self, line: int):
        self.line = line
        return self

    def scroll(self, lines: int):
        """Scroll the page by `lines` line pitches (positive = content moves up)."""
        dy = lines * self.doc.pitch
        self.doc.offset += dy
        lay, idx = self.doc.visible()
        self.eye = (self.eye[0], self.eye[1] - dy)
        self.events.append(SimEvent(self.t, layout=lay, shift=(0.0, -dy), doc_index=idx))
        self._fixate(self.eye[0], self.eye[1], self.line, 0.3)
        return self


# ---------------------------------------------------------------- evaluation
@dataclass
class Metrics:
    accuracy: float              # share of reading time the right line was highlighted
    spurious_switches: int       # highlight changes to a line that wasn't being read
    mean_latency: float          # s from true line change to highlight change
    max_latency: float
    held_when_away: bool         # highlight never moved while not looking
    switches: int


def run_scenario(events: list[SimEvent], estimator, gfilter, grace: float = 0.8) -> Metrics:
    """Drive a filter+estimator with simulated events and score the result."""
    doc_index: list[int] = []
    correct = total = spurious = switches = 0
    latencies, pending = [], None
    held = True
    last_truth, cur_doc = None, None
    truth_change_t = -1e9
    for ev in events:
        if ev.layout is not None:
            doc_index = ev.doc_index or list(range(len(ev.layout)))
            estimator.set_layout(ev.layout, ev.shift, ev.t)
            st = estimator.status()
            cur_doc = doc_index[st.line_index] if st.line_index is not None else None
            continue
        if ev.face_lost:
            estimator.engine_lost(ev.t)
        st = None
        for fg in gfilter.push(ev.sample):
            st = estimator.update(fg)
        st = estimator.tick(ev.t) if st is None else st
        new_doc = doc_index[st.line_index] if st.line_index is not None else None
        if new_doc != cur_doc and new_doc is not None:
            switches += 1
            if ev.truth is None:
                held = False
            if new_doc != ev.truth:
                spurious += 1
        cur_doc = new_doc
        if ev.truth != last_truth:
            if ev.truth is not None and last_truth is not None and ev.truth != last_truth:
                truth_change_t = ev.t
                pending = (ev.t, ev.truth)
            elif ev.truth is not None:
                truth_change_t = ev.t
            last_truth = ev.truth
        if pending and cur_doc == pending[1]:
            latencies.append(ev.t - pending[0])
            pending = None
        if ev.truth is not None and ev.t - truth_change_t > grace:
            total += 1
            correct += cur_doc == ev.truth
    return Metrics(correct / max(1, total), spurious,
                   sum(latencies) / len(latencies) if latencies else 0.0,
                   max(latencies) if latencies else 0.0, held, switches)
