"""Cleaning up raw gaze samples before anything tries to interpret them.

Webcam gaze is noisy (tens of pixels of jitter), occasionally wildly wrong
(one-frame spikes from landmark glitches), and sometimes missing (blinks,
face lost). This module does three things, in order:

1. Validity:  drops NaN / blink / non-finite samples.
2. Spike rejection with jump confirmation: a sample far from the current
   estimate is *held*, not used. If the next sample lands near it, the eye
   really moved (a saccade) and both are accepted; otherwise it was a spike
   and is discarded. One bad sample can therefore never move anything.
3. Adaptive smoothing (One Euro filter): heavy smoothing while the eye is
   still, light smoothing while it moves, so the output is steady during a
   fixation but does not lag far behind a deliberate move.

It also keeps a robust running estimate of the noise level (sigma), which
the reading estimator uses as its measurement uncertainty.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class GazeSample:
    """One measurement from an eye-tracking engine, in capture pixels."""
    t: float
    x: float
    y: float
    quality: float = 1.0      # engine-supplied 0..1 (head pose vs calibration etc.)
    blink: bool = False


@dataclass(frozen=True)
class Jump:
    """A confirmed large eye movement (saccade) from (x0, y0) to (x1, y1)."""
    t: float
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def dx(self): return self.x1 - self.x0

    @property
    def dy(self): return self.y1 - self.y0


@dataclass(frozen=True)
class FilteredGaze:
    t: float
    x: float            # smoothed
    y: float
    raw_x: float        # spike-free but unsmoothed (used as evidence)
    raw_y: float
    sigma: float        # current noise estimate, px
    speed: float        # smoothed speed, px/s
    quality: float
    jump: Jump | None = None


class _LowPass:
    def __init__(self):
        self.y = None

    def __call__(self, x, a):
        self.y = x if self.y is None else a * x + (1 - a) * self.y
        return self.y


class OneEuro:
    """Casiez et al. 2012. Cutoff rises with speed: smooth when still, responsive when moving."""

    def __init__(self, min_cutoff=1.0, beta=0.005, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self._x, self._dx = _LowPass(), _LowPass()
        self._last = None
        self.speed = 0.0

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def reset(self, x=None):
        self._x, self._dx = _LowPass(), _LowPass()
        self._last = None
        if x is not None:
            self._x.y = x
        self.speed = 0.0

    def __call__(self, x, dt):
        if self._x.y is None or dt <= 0:
            self._x.y = x if self._x.y is None else self._x.y
            return self._x.y
        dx = (x - self._x.y) / dt
        edx = self._dx(dx, self._alpha(self.d_cutoff, dt))
        self.speed = edx
        cutoff = self.min_cutoff + self.beta * abs(edx)
        return self._x(x, self._alpha(cutoff, dt))


class GazeFilter:
    def __init__(self, smoothing: float = 0.5, prior_sigma: float = 45.0, spike_k: float = 3.5):
        self.prior_sigma = prior_sigma
        self.spike_k = spike_k
        self.configure(smoothing)
        self.reset()

    def configure(self, smoothing: float):
        """0 = raw-ish and snappy .. 1 = very smooth."""
        s = min(1.0, max(0.0, smoothing))
        self.min_cutoff = 3.0 * (1 - s) + 0.3 * s       # Hz while still
        self.beta = 0.006 * (1 - s) + 0.0008 * s
        for f in getattr(self, "_fx", None), getattr(self, "_fy", None):
            if f is not None:
                f.min_cutoff, f.beta = self.min_cutoff, self.beta

    def reset(self):
        self._fx = OneEuro(self.min_cutoff, self.beta)
        self._fy = OneEuro(self.min_cutoff, self.beta)
        self._est = None                 # (x, y) last accepted raw position
        self._pending: GazeSample | None = None
        self._last_t = None
        self.sigma = self.prior_sigma
        self._diffs = deque(maxlen=120)
        self._last_raw = None
        self.spikes = 0
        self.accepted = 0

    # --------------------------------------------------------------------
    def _accept(self, s: GazeSample, jump: Jump | None) -> FilteredGaze:
        dt = 0.0 if self._last_t is None else min(0.25, s.t - self._last_t)
        if jump is not None:
            self._fx.reset(s.x)
            self._fy.reset(s.y)
        x = self._fx(s.x, dt) if dt > 0 else (self._fx._x.y if self._fx._x.y is not None else s.x)
        y = self._fy(s.y, dt) if dt > 0 else (self._fy._x.y if self._fy._x.y is not None else s.y)
        if self._fx._x.y is None:
            self._fx._x.y, self._fy._x.y = s.x, s.y
            x, y = s.x, s.y
        self._est = (s.x, s.y)
        self._last_t = s.t
        self.accepted += 1
        speed = math.hypot(self._fx.speed, self._fy.speed)
        return FilteredGaze(s.t, x, y, s.x, s.y, self.sigma, speed, s.quality, jump)

    def push(self, s: GazeSample | None) -> list[FilteredGaze]:
        """Feed one sample (None = nothing this frame). Returns 0, 1 or 2 accepted outputs."""
        if s is None or s.blink or not (math.isfinite(s.x) and math.isfinite(s.y)):
            return []
        # White-noise level from successive raw differences (before any gating,
        # so the estimate can't talk itself down): slow drift and the eye's own
        # slow movement mostly cancel, and the median ignores saccades/spikes.
        if self._last_raw is not None and s.t - self._last_raw[0] < 0.2:
            self._diffs.append(abs(s.x - self._last_raw[1]))
            self._diffs.append(abs(s.y - self._last_raw[2]))
            if len(self._diffs) >= 20:
                med = sorted(self._diffs)[len(self._diffs) // 2]
                self.sigma = max(6.0, 1.4826 * med / math.sqrt(2))
        self._last_raw = (s.t, s.x, s.y)
        if self._est is None:
            return [self._accept(s, None)]

        gate = self.spike_k * self.sigma
        fx = self._fx._x.y if self._fx._x.y is not None else self._est[0]
        fy = self._fy._x.y if self._fy._x.y is not None else self._est[1]
        far = math.hypot(s.x - fx, s.y - fy) > gate

        if self._pending is not None:
            p = self._pending
            self._pending = None
            if math.hypot(s.x - p.x, s.y - p.y) <= max(2.0 * self.sigma, 0.5 * gate):
                # confirmed: the eye really moved there
                jump = Jump(s.t, fx, fy, (p.x + s.x) / 2, (p.y + s.y) / 2)
                first = self._accept(GazeSample(p.t, jump.x1, jump.y1, p.quality), jump)
                return [first, self._accept(s, None)]
            self.spikes += 1                       # the held sample was a spike
            if far:
                self._pending = s                  # this one might start a real jump
                return []
            return [self._accept(s, None)]
        if far:
            self._pending = s
            return []
        return [self._accept(s, None)]
