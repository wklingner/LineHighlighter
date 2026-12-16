"""Reading-position estimation: from noisy gaze to "the line you are reading".

Gaze tracking answers "where is the eye pointing right now?".
Reading tracking answers "which line is this person in the middle of?".
The second changes slowly and predictably; the first is noisy. So we keep a
*belief* - a probability for every line on screen - and update it like a
hidden-Markov forward filter:

  predict:  reading moves forward. Each second there is a good chance of
            moving to the next line, a small chance of going back one line,
            and a very small chance of jumping anywhere (nearer jumps more
            likely). A detected return sweep (big leftward saccade from the
            end of a line) boosts "next line" right away.

  update:   each gaze sample is evidence, weighted by how well it fits each
            line vertically (and horizontally, if it lies outside the line).
            The noise model is a Gaussian plus a small uniform "outlier" floor,
            so one wild sample can only nudge the belief. Successive webcam
            samples are correlated, so evidence is tempered by time
            (about 1/tau independent looks per second) rather than by
            sample count.

The highlighted line changes only when another line's probability is high,
clearly above the current one, and stays so for a short dwell. Around this
sits a behaviour state machine (reading, next line, paused, looking away,
searching, scrolling, tracking lost) that decides when evidence should be
used at all - e.g. nothing seen while looking away can move your place.

A slow vertical bias estimate absorbs calibration offset while the reader is
confidently on a line (bounded, so it cannot run away).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

from .gaze_filter import FilteredGaze
from .geometry import Layout, TextLine
from .states import ReadingState as S


def lerp(a, b, t):
    return a + (b - a) * min(1.0, max(0.0, t))


@dataclass
class ReadingParams:
    sensitivity: float = 0.5          # 0 steady .. 1 responsive
    glance_sensitivity: float = 0.5   # 0 tolerant .. 1 quick to call "looking away"
    drift_correction: bool = True
    drift_sigma: float = 15.0         # slowly-varying gaze error, px (from calibration)
    lost_after_s: float = 0.6
    pause_after_s: float = 2.0


@dataclass
class Tuning:
    """Internal model constants (tuned with tools/benchmark.py on simulated readers)."""
    r_next: tuple = (0.02, 0.08)       # spontaneous next-line rate /s (steady, responsive)
    r_prev: float = 0.01
    r_jump: tuple = (0.01, 0.05)
    sweep_boost: float = 0.9           # share of belief moved down on a return sweep
    switch_thr: tuple = (0.85, 0.6)
    switch_margin: float = 0.3
    dwell: tuple = (0.25, 0.06)
    window: tuple = (0.8, 0.35)        # evidence averaging window, s
    drift_tau: float = 1.5             # s, fast drift follower while reading
    drift_clamp: float = 0.25          # x pitch
    bias_tau: float = 8.0              # s, slow calibration-offset follower
    bias_clamp: float = 0.35           # x pitch
    drift_resid: float = 1.0           # share of drift_sigma left after following
    drift_corr_s: float = 2.0          # how long slow tracker error stays correlated
    end_zone: float = 0.7              # reached this share of the line = "near the end"
    start_zone: float = 0.4            # back within this share = "at the start of a line"
    sweep_window_s: float = 2.0        # end -> start within this time counts as a line change
    anticipate: float = 3.0            # next-line rate multiplier once near the end
    run_min_s: float = 0.6             # a reading run: moving right for at least this long…
    run_min_h: float = 4.0             # …covering at least this many line heights
    return_max_s: float = 0.6          # the move back left must be this quick…
    return_share: float = 0.5          # …and cover at least this share of the run
    start_at_paragraph: bool = True    # first highlight: start of the paragraph unless reading a line
    reading_pattern: bool = True       # slow right + quick left = next line
    lock_dwell: float = 1.2            # s the first choice must hold before the highlight appears
    zones: int = 4                     # screen split into this many columns for offset learning
    zone_clamp: float = 0.9            # x pitch: how far one zone may differ from the average


# For an exact pointer (mouse mode): no wandering error, so short evidence
# windows and dwells - the highlight follows almost immediately.
PRECISE = Tuning(window=(0.15, 0.1), dwell=(0.05, 0.03), lock_dwell=0.1,
                 start_at_paragraph=False, reading_pattern=False)


@dataclass(frozen=True)
class ReadingStatus:
    state: S
    line_index: int | None
    line: TextLine | None
    confidence: float
    focus_x: float | None = None
    gaze: tuple[float, float] | None = None
    certainty: float = 0.0            # posterior of the current line
    bias_y: float = 0.0
    changed: bool = False             # the highlighted line changed with this status


class ReadingEstimator:
    OUTLIER = 0.03

    def __init__(self, params: ReadingParams | None = None, tuning: Tuning | None = None):
        self.p = params or ReadingParams()
        self.k = tuning or Tuning()
        self.layout = Layout()
        self.reset()

    # ------------------------------------------------------------ control
    def reset(self, keep_layout=True):
        if not keep_layout:
            self.layout = Layout()
        n = len(self.layout)
        self.b = np.full(n, 1.0 / n) if n else np.zeros(0)
        self.cur: int | None = None
        self.state = S.TRACKING
        self.bias_y = 0.0                  # slow: calibration offset (average over zones)
        self.zone_bias = np.zeros(self.k.zones if hasattr(self, "k") else 4)
        self.zone_sigma = np.full(len(self.zone_bias), 35.0)   # jitter measured per zone
        self._last_raw = None
        self.drift_y = 0.0                 # fast: wandering tracker error
        self.last_t: float | None = None
        self.last_sample_t: float | None = None
        self._off_since = None
        self._on_since = None
        self._away_start = None
        self._cand, self._cand_since = None, 0.0
        self._until = 0.0                  # expiry for LINE_TRANSITION / SCROLLING
        self._recent = deque()             # (t, x, y) smoothed, for pause detection
        self._win = deque()                # (t, raw_x, raw_y) since the last saccade
        self._jumps = deque()              # times of big vertical jumps
        self._reset_progress()
        self._reset_run()
        self._quality = 1.0
        self.evidence = None
        self._sigma = 45.0
        self._gaze = None
        self._prepare()

    def _zone(self, x: float) -> int:
        W = max(1.0, float(self.layout.width or 1))
        return int(min(len(self.zone_bias) - 1, max(0, x / W * len(self.zone_bias))))

    def _bias_at(self, x: float) -> float:
        """Calibration offset where the person is looking. Webcam calibration is
        often off by different amounts on different sides of the screen."""
        return float(self.zone_bias[self._zone(x)])

    def _finished_line(self, g: FilteredGaze) -> int:
        """Which line was just finished? Normally the current one - but if the
        reading run stopped far short of its end and exactly where a neighbouring
        line ends (short last lines of paragraphs), we were one line off."""
        cur = self.cur
        x_end = getattr(self, "_run_end_x", None)
        if x_end is None:
            return cur
        sx = max(40.0, 1.5 * g.sigma)

        def fit(i):
            return math.exp(-0.5 * ((x_end - (self._x1[i] - 0.5 * self._h[i])) / sx) ** 2) + 1e-6

        best, best_fit = cur, fit(cur)
        for i in (cur - 1, cur + 1):
            if 0 <= i < len(self._x1) and fit(i) > 8 * best_fit:
                best, best_fit = i, fit(i)
        return best

    def _starting_line(self, best: int) -> int:
        """Where to start: the first line of the paragraph being looked at,
        unless the reader is already reading along a line (then that line)."""
        if not self.k.start_at_paragraph:
            return best
        para = self.layout.lines[best].paragraph
        first = best
        while first > 0 and self.layout.lines[first - 1].paragraph == para:
            first -= 1
        # one line below the paragraph start is within normal tracker error:
        # people almost always start at the top of a paragraph
        if best - first <= 1 or not self._reading_along():
            return first
        return best

    def _reset_run(self, t=None, x=None):
        self._run = None if x is None else [t, x, t, x]     # start_t, start_x, max_t, max_x

    def _track_run(self, g: FilteredGaze) -> bool:
        """The reading pattern: a slow, steady move to the right (reading along a
        line), then a quick move back to the left (return sweep). Returns True
        when that pattern completes. Where on the screen it happens doesn't
        matter - that's what keeps a reader's place when the tracker's
        absolute position is off."""
        x, t = g.x, g.t
        r = getattr(self, "_run", None)
        if r is None:
            self._reset_run(t, x)
            return False
        st, sx, mt, mx = r
        if x >= mx:
            r[2], r[3] = t, x
            return False
        h = max(8.0, self.layout.typical_height if len(self.layout) else 16.0)
        run_len, run_time = mx - sx, mt - st
        drop = mx - x
        k = self.k
        min_drop = max(k.run_min_h * h, 2.5 * max(6.0, g.sigma))
        if drop >= min_drop:
            quick = (t - mt) <= k.return_max_s or (g.jump is not None and g.jump.dx < 0)
            if (quick and run_time >= k.run_min_s and run_len >= k.run_min_h * h
                    and drop >= k.return_share * run_len):
                self._run_end_x = mx                 # where the finished line ended
                self._reset_run(t, x)
                return True
            self._reset_run(t, x)              # a slow drift back or a short look back: start over
        elif drop > 0.5 * min_drop and t - mt > 1.5:
            self._reset_run(t, x)              # stalled well behind the furthest point: new run
        return False

    def _reading_along(self) -> bool:
        """Is the reader currently moving right along a line (not just staring)?"""
        r = getattr(self, "_run", None)
        if r is None:
            return False
        h = max(8.0, self.layout.typical_height if len(self.layout) else 16.0)
        return r[2] - r[0] >= self.k.run_min_s and r[3] - r[1] >= self.k.run_min_h * h

    def _reset_progress(self):
        """Forget how far along the current line the reader has got."""
        self._prog_max = 0.0               # furthest point reached, as a share of the line
        self._right_t = None               # last time the gaze was near the line's end
        self._right_xy = None

    def _track_progress(self, g: FilteredGaze):
        """Reading moves left to right. Remember how far along the line we've
        got, and when we were last near its end."""
        if self.cur is None or self.cur >= len(self.layout):
            return None
        ln = self.layout.lines[self.cur]
        w = max(1.0, ln.x1 - ln.x0)
        rel = (g.x - ln.x0) / w
        if abs(g.y - self._bias_at(g.x) - self.drift_y - ln.cy) < 2.5 * self.pitch:
            self._prog_max = max(self._prog_max, min(1.0, rel))
            if rel >= self.k.end_zone:
                self._right_t, self._right_xy = g.t, (g.x, g.y)
        return rel

    def configure(self, params: ReadingParams, tuning: Tuning | None = None):
        self.p = params
        if tuning is not None:
            self.k = tuning

    def _prepare(self):
        L = self.layout.lines
        n = len(L)
        self._cy = np.array([l.cy for l in L], float)
        self._x0 = np.array([l.x0 for l in L], float)
        self._x1 = np.array([l.x1 for l in L], float)
        self._h = np.array([l.height for l in L], float)
        if n:
            idx = np.arange(n)
            d = np.abs(idx[:, None] - idx[None, :]).astype(float)
            k = 1.0 / (1.0 + d / 3.0)
            np.fill_diagonal(k, 0.0)
            k /= np.maximum(k.sum(axis=1, keepdims=True), 1e-12)
            self._jump_k = k                # row i: where a jump from i lands
        else:
            self._jump_k = np.zeros((0, 0))
        pitches = [b.cy - a.cy for a, b in zip(L, L[1:]) if a.column == b.column and b.cy > a.cy]
        self.pitch = float(np.median(pitches)) if pitches else max(16.0, self.layout.typical_height * 1.5)

    # ------------------------------------------------------------ layout
    def set_layout(self, layout: Layout, shift: tuple[float, float] | None = None, now: float | None = None):
        """Install new text lines. `shift` = measured scroll (dx, dy) in px, if known."""
        old_lines, old_b, old_cur = self.layout.lines, self.b, self.cur
        self.layout = layout
        self._prepare()
        n = len(layout)
        if n == 0:
            self.b, self.cur = np.zeros(0), None
            return
        dx, dy = shift if shift is not None else (0.0, 0.0)
        mapping = self._map_lines(old_lines, layout.lines, dx, dy) if old_lines else {}
        nb = np.full(n, 1e-3 / n)
        for i, j in mapping.items():
            nb[j] += old_b[i]
        if not mapping:
            nb[:] = 1.0 / n
        self.b = nb / nb.sum()
        self.cur = mapping.get(old_cur) if old_cur is not None else None
        self._cand = None
        if self.cur is None and old_cur is not None:
            self.b[:] = 1.0 / n              # lost our line: re-acquire from gaze
            self.state = S.SEARCHING if self.state not in (S.TRACKING_LOST, S.GLANCING_AWAY) else self.state
        if shift is not None and (abs(dy) > 1 or abs(dx) > 1) and self.cur is not None:
            self.state, self._until = S.SCROLLING, (now or self.last_t or 0.0) + 0.6

    @staticmethod
    def _map_lines(old, new, dx, dy):
        out = {}
        if not new:
            return out
        ncy = np.array([l.cy for l in new])
        for i, ol in enumerate(old):
            cy = ol.cy + dy
            j = int(np.argmin(np.abs(ncy - cy)))
            nl = new[j]
            tol = 0.45 * max(ol.height, nl.height)
            ox = min(ol.x1 + dx, nl.x1) - max(ol.x0 + dx, nl.x0)
            if abs(nl.cy - cy) <= tol and ox > 0.5 * min(ol.x1 - ol.x0, nl.x1 - nl.x0):
                out[i] = j
        return out

    # ------------------------------------------------------------ inputs
    def engine_lost(self, now: float) -> ReadingStatus:
        if self.state not in (S.TRACKING_LOST,):
            self._away_start = self._away_start or now
        self.state = S.TRACKING_LOST
        return self.status()

    def tick(self, now: float) -> ReadingStatus:
        """Time-based transitions; call regularly even without samples."""
        if self.last_sample_t is not None and now - self.last_sample_t > self.p.lost_after_s:
            if self.state != S.TRACKING_LOST:
                self._away_start = self._away_start or self.last_sample_t
                self.state = S.TRACKING_LOST
        if self.state in (S.LINE_TRANSITION, S.SCROLLING) and now >= self._until:
            self.state = S.READING if self.cur is not None else S.TRACKING
        return self.status()

    def update(self, g: FilteredGaze) -> ReadingStatus:
        t = g.t
        dt = 0.033 if self.last_t is None else min(0.25, max(0.0, t - self.last_t))
        self.last_t = self.last_sample_t = t
        self._sigma, self._quality = g.sigma, 0.8 * self._quality + 0.2 * g.quality
        self._gaze = (g.x, g.y)
        if self.state == S.TRACKING_LOST:
            self.state = S.GLANCING_AWAY          # resume through the away logic below
            self._on_since = None
        n = len(self.layout)
        if n == 0:
            self.state = S.TRACKING
            return self.status()

        if self._off_text(g):
            self._on_since = None
            self._off_since = self._off_since if self._off_since is not None else t
            away_time = lerp(0.6, 0.15, self.p.glance_sensitivity)
            if self.state == S.GLANCING_AWAY or t - self._off_since >= away_time:
                if self.state != S.GLANCING_AWAY:
                    self._away_start = self._off_since
                self.state = S.GLANCING_AWAY
                return self.status()
            return self.status()                  # possibly away: don't use as evidence yet
        self._off_since = None
        if self.state == S.GLANCING_AWAY:
            self._on_since = self._on_since if self._on_since is not None else t
            if t - self._on_since < 0.12:
                return self.status()
            self._resume(t)

        changed = self._filter_step(g, dt)
        self._update_state(g, changed)
        st = self.status()
        if changed:
            st = ReadingStatus(**{**st.__dict__, "changed": True})
        return st

    # ------------------------------------------------------------ internals
    def _off_text(self, g: FilteredGaze) -> bool:
        W, H = self.layout.width, self.layout.height
        s = max(12.0, g.sigma)
        if W and H and (g.x < -s or g.y < -s or g.x > W + s or g.y > H + s):
            return True
        k = lerp(4.5, 2.0, self.p.glance_sensitivity)
        dv = np.maximum(0.0, np.abs(g.y - self._bias_at(g.x) - self.drift_y - self._cy) - self._h / 2)
        dh = np.maximum(0.0, np.maximum(self._x0 - g.x, g.x - self._x1))
        d = np.sqrt(dv ** 2 + dh ** 2).min()
        return d > k * s + 0.5 * self.pitch

    def _resume(self, t):
        """Back from looking away / tracking loss: loosen the belief a little."""
        away = t - (self._away_start or t)
        w = min(0.5, away / 10.0)
        if w > 0 and len(self.b):
            self.b = (1 - w) * self.b + w * (self._jump_k.T @ self.b)
            self.b /= self.b.sum()
        self._away_start = None
        self.state = S.READING if self.cur is not None else S.TRACKING

    def _predict(self, dt, g: FilteredGaze):
        s = self.p.sensitivity
        k = self.k
        rel = self._track_progress(g)
        r_next = lerp(*k.r_next, s) * (0.1 if self.state == S.PAUSED else 1.0)
        if self._prog_max >= k.end_zone + 0.1:
            r_next *= k.anticipate              # near the end of the line: next line is coming
        r_prev, r_jump = k.r_prev, lerp(*k.r_jump, s)
        if self.state == S.SEARCHING:
            r_jump *= 4
        pn, pp, pj = (1 - math.exp(-r * dt) for r in (r_next, r_prev, r_jump))
        b = self.b
        down = np.zeros_like(b)
        down[1:] += b[:-1]
        down[-1] += b[-1]
        up = np.zeros_like(b)
        up[:-1] += b[1:]
        up[0] += b[0]
        jump = self._jump_k.T @ b
        nb = (1 - pn - pp - pj) * b + pn * down + pp * up + pj * jump

        # The reading pattern (slow right, quick left) means "next line", wherever
        # it happens on screen. It is trusted over the gaze's vertical position.
        if (self.k.reading_pattern and self._track_run(g) and self.cur is not None
                and self.cur + 1 < len(nb)):
            j = g.jump
            if j is None or abs(j.dy) < 2.5 * self.pitch + 1.2 * g.sigma:
                done = self._finished_line(g)
                nb = 0.1 * nb + 0.9 * self._shift_down(self._concentrate(nb, done))
                self._sweep_to = min(done + 1, len(nb) - 1)
                self._sweep_forced = True
                self._reset_progress()
                self.b = nb
                return

        # Progress-based return sweep: we were at the end of the line and are now
        # back at the start. Works even when the jump itself is too noisy to see
        # (e.g. tracking that is poor on one side of the screen).
        if (rel is not None and self._right_t is not None and rel < k.start_zone
                and g.t - self._right_t < k.sweep_window_s and self.cur + 1 < len(nb)):
            from types import SimpleNamespace
            rx, ry = self._right_xy
            fake = SimpleNamespace(x0=rx, dy=g.y - ry)
            nb = self._sweep_evidence(nb, fake, g)
            nb = (1 - k.sweep_boost) * nb + k.sweep_boost * self._shift_down(nb)
            self._sweep_to = self.cur + 1
            self._reset_progress()
            self.b = nb
            return

        j = g.jump
        if j is not None and self.cur is not None:
            cl = self.layout.lines[self.cur]
            width = max(1.0, cl.x1 - cl.x0)
            slack = max(self.pitch, 1.2 * g.sigma)    # sweep end-points are noisy too
            if j.dx < -max(2.5 * g.sigma, 0.35 * width) and j.x0 > cl.x0 + 0.5 * width \
                    and -slack < j.dy < 3.0 * self.pitch + slack:
                nb = self._sweep_evidence(nb, j, g)
                nb = (1 - k.sweep_boost) * nb + k.sweep_boost * self._shift_down(nb)  # return sweep
                if self.cur + 1 < len(nb):
                    self._sweep_to = self.cur + 1
                self._reset_progress()
            elif abs(j.dy) > 2.5 * self.pitch:
                self._jumps.append(j.t)
                nb = 0.7 * nb + 0.3 * (self._jump_k.T @ nb)      # deliberate relocation
        self.b = nb

    def _sweep_evidence(self, b, j, g):
        """A return sweep tells us where the finished line *ended* (start x of
        the sweep) and how far down the next line is. Short last lines of
        paragraphs and paragraph gaps make this a strong clue to which line
        was really being read - something vertical gaze alone cannot give."""
        sig_x = max(40.0, 1.5 * g.sigma)
        end_l = np.exp(-0.5 * ((j.x0 - (self._x1 - 0.5 * self._h)) / sig_x) ** 2)
        nxt_dy = np.append(np.diff(self._cy), self.pitch)
        sig_y = max(0.5 * self.pitch, 1.5 * g.sigma)
        dy_l = np.exp(-0.5 * ((j.dy - nxt_dy) / sig_y) ** 2)
        e = (0.85 * end_l * dy_l + 0.15) ** 0.7
        nb = b * e
        return nb / nb.sum()

    @staticmethod
    def _concentrate(b, i, w=0.8):
        """Belief with extra weight on line i (we know where the reader just was)."""
        nb = (1 - w) * b
        nb[i] += w
        return nb

    @staticmethod
    def _shift_down(b):
        d = np.zeros_like(b)
        d[1:] += b[:-1]
        d[-1] += b[-1]
        return d

    def _window(self, g: FilteredGaze):
        """Average of recent samples since the last big saccade.

        Individual webcam samples are too noisy to separate neighbouring
        lines, but the white part of the noise averages out over a fixation
        group; the slowly wandering part does not (drift_sigma)."""
        W = lerp(*self.k.window, self.p.sensitivity)
        if g.jump is not None:
            self._win.clear()
        self._win.append((g.t, g.raw_x, g.raw_y))
        while self._win and g.t - self._win[0][0] > W:
            self._win.popleft()
        n = len(self._win)
        my = sum(w[2] for w in self._win) / n
        # how jittery is tracking *here*? (often much worse on one side of the screen)
        z = self._zone(g.raw_x)
        if self._last_raw is not None and g.t - self._last_raw[0] < 0.2 and self._zone(self._last_raw[1]) == z:
            d = abs(g.raw_y - self._last_raw[2])
            d = min(d, 4 * self.zone_sigma[z])
            self.zone_sigma[z] += 0.03 * (d / 1.128 - self.zone_sigma[z])
        self._last_raw = (g.t, g.raw_x, g.raw_y)
        sig_w = max(6.0, g.sigma, float(self.zone_sigma[z]))
        ds = self.p.drift_sigma * (self.k.drift_resid if self.p.drift_correction else 1.0)
        s_obs = math.sqrt(ds ** 2 + sig_w ** 2 / n)
        share = ds ** 2 / s_obs ** 2
        if self.cur is not None and ds > 0:
            # a discrepancy far beyond what drift can explain is not drift:
            # stop discounting it, so deliberate moves are followed promptly
            z = abs(my - self._bias_at(self._win[-1][1]) - self.drift_y - self._cy[self.cur]) / ds
            share *= math.exp(-0.5 * max(0.0, z - 2.5) ** 2)
        self._drift_share = share
        return my, s_obs, W

    def _likelihood(self, g: FilteredGaze, my: float, s_obs: float):
        y = my - self._bias_at(g.x) - self.drift_y
        sy = np.sqrt(s_obs ** 2 + (0.2 * self._h) ** 2)
        sx = 1.5 * max(8.0, g.sigma) + 0.5 * self._h
        dy = y - self._cy
        dxo = np.maximum(0.0, np.maximum(self._x0 - g.x, g.x - self._x1))
        dens = np.exp(-0.5 * (dy / sy) ** 2 - 0.5 * (dxo / sx) ** 2) / (sy * 2.5066)
        H = max(self.layout.height, 1)
        return (1 - self.OUTLIER) * dens + self.OUTLIER / H

    def _filter_step(self, g: FilteredGaze, dt) -> bool:
        self._predict(dt, g)
        my, s_obs, W = self._window(g)
        # Successive windows share the slowly-varying part of the error, so
        # they are not independent looks: temper evidence by its correlation time.
        corr = 0.5 * W + self.k.drift_corr_s * getattr(self, "_drift_share", 0.0)
        if self.state in (S.SEARCHING, S.TRACKING) or self.cur is None:
            corr /= 3.0                       # need an absolute fix: listen harder
        kappa = min(1.0, max(dt, 0.005) / corr)
        like = self._likelihood(g, my, s_obs)
        self.evidence = (g.x, my - self._bias_at(g.x) - self.drift_y)   # for the diagnostic overlay
        nb = self.b * like ** kappa
        tot = nb.sum()
        if tot <= 0 or not np.isfinite(tot):
            return False
        self.b = nb / tot
        self.b = np.maximum(self.b, 1e-9)
        self.b /= self.b.sum()

        best = int(np.argmax(self.b))
        pb = float(self.b[best])
        t = g.t
        sweep, self._sweep_to = getattr(self, "_sweep_to", None), None
        forced, self._sweep_forced = getattr(self, "_sweep_forced", False), False
        if sweep is not None and self.cur is not None and (forced or self.b[sweep] >= 0.35):
            # finished a line and swept back to the start of the next: that is
            # the clearest signal reading gives us, so follow it at once
            self._prev_cur, self.cur, self._cand = self.cur, sweep, None
            return True
        if self.cur is None:
            if pb >= 0.5:
                if self._cand != best:
                    self._cand, self._cand_since = best, t
                elif t - self._cand_since >= self.k.lock_dwell:
                    self.cur, self._cand = self._starting_line(best), None
                    self.b = self._concentrate(self.b, self.cur, 0.7)
                    return True
            return False
        if best == self.cur:
            self._cand = None
            self._learn_bias(g, dt)
            return False
        thr = lerp(*self.k.switch_thr, self.p.sensitivity)
        if pb >= thr and pb - float(self.b[self.cur]) >= self.k.switch_margin:
            if self._cand != best:
                self._cand, self._cand_since = best, t
            dwell = lerp(*self.k.dwell, self.p.sensitivity)
            if best != self.cur + 1:
                dwell *= 2
            if t - self._cand_since >= dwell:
                self._prev_cur, self.cur, self._cand = self.cur, best, None
                return True
        else:
            self._cand = None
        return False

    def _learn_bias(self, g: FilteredGaze, dt):
        """While confidently reading one line, the average vertical error is
        tracker error, not eye movement: follow it (fast part = drift, slow
        part = calibration offset). Both are clamped so a wrong line can never
        be made fully self-consistent."""
        if not self.p.drift_correction or self.state not in (S.READING, S.PAUSED):
            return
        if self.b[self.cur] < 0.8 or len(self._win) < 5:
            return
        r = sum(w[2] for w in self._win) / len(self._win) - self._cy[self.cur]
        k = self.k
        # per-zone offset; the average over zones is clamped tightly (so the whole
        # screen can never drift a full line), single zones may differ more
        z = self._zone(self._win[-1][1])
        zb = self.zone_bias
        zb[z] += (dt / k.bias_tau) * (r - self.drift_y - zb[z])
        lim_b = k.bias_clamp * self.pitch
        mean = float(np.clip(zb.mean(), -lim_b, lim_b))
        dev = np.clip(zb - zb.mean(), -k.zone_clamp * self.pitch, k.zone_clamp * self.pitch)
        self.zone_bias = mean + dev
        self.bias_y = mean
        lim_d = k.drift_clamp * self.pitch
        self.drift_y += (dt / k.drift_tau) * (r - self.zone_bias[z] - self.drift_y)
        self.drift_y = float(min(lim_d, max(-lim_d, self.drift_y)))

    def _update_state(self, g: FilteredGaze, changed: bool):
        t = g.t
        self._recent.append((t, g.x, g.y))
        while self._recent and t - self._recent[0][0] > self.p.pause_after_s:
            self._recent.popleft()
        while self._jumps and t - self._jumps[0] > 2.0:
            self._jumps.popleft()

        if changed:
            self._reset_progress()
            self._reset_run(t, g.x)
            prev = getattr(self, "_prev_cur", None)
            if prev is not None and self.cur == prev + 1:
                self.state, self._until = S.LINE_TRANSITION, t + 0.5
            else:
                self.state = S.READING
            return
        if self.state in (S.LINE_TRANSITION, S.SCROLLING) and t < self._until:
            return
        top = float(self.b.max()) if len(self.b) else 0.0
        if len(self._jumps) >= 2 or (self.cur is not None and top < 0.3) or \
                (self.state == S.SEARCHING and top < 0.6):
            self.state = S.SEARCHING
            return
        if self.cur is None:
            self.state = S.TRACKING
            return
        span = self._recent[-1][0] - self._recent[0][0] if self._recent else 0.0
        if span >= 0.9 * self.p.pause_after_s:
            xs = [r[1] for r in self._recent]
            ys = [r[2] for r in self._recent]
            still = max(25.0, 0.8 * self._sigma)
            if max(xs) - min(xs) < still and max(ys) - min(ys) < still:
                self.state = S.PAUSED
                return
        self.state = S.READING

    # ------------------------------------------------------------ output
    def runner_up(self):
        """(line index, probability) of the second most likely line, or None."""
        if len(self.b) < 2:
            return None
        order = np.argsort(self.b)[::-1]
        j = int(order[1] if order[0] == self.cur else order[0])
        return j, float(self.b[j])

    def status(self) -> ReadingStatus:
        line = self.layout.lines[self.cur] if self.cur is not None and self.cur < len(self.layout) else None
        cert = float(self.b[self.cur]) if line is not None else 0.0
        noise_q = 1.0 / (1.0 + max(0.0, self._sigma / max(self.pitch, 1.0) - 1.0) * 0.3)
        conf = cert * self._quality * noise_q
        if self.state in (S.GLANCING_AWAY, S.TRACKING_LOST):
            conf *= 0.5
        fx = None
        if line is not None and self._gaze is not None:
            fx = float(min(line.x1, max(line.x0, self._gaze[0])))
        return ReadingStatus(self.state, self.cur if line is not None else None, line,
                             float(max(0.0, min(1.0, conf))), fx, self._gaze, cert,
                             self.bias_y + self.drift_y)
