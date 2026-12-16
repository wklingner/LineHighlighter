"""Calibration maths and storage (no UI here).

We drive calibration ourselves rather than calling EyeTrax's
`run_9_point_calibration`, because that routine opens its own OpenCV window
(blocking the app), sizes targets from `screeninfo` monitor 0 (wrong display
and unit on multi-monitor / Retina setups) and reports no accuracy.

Instead: targets are placed in Qt global coordinates on the chosen display,
EyeTrax features are collected for each target, the EyeTrax model is trained
on the training points, and held-out validation points measure real
accuracy. The final model is then retrained on all points.
"""
from __future__ import annotations

import pickle
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

TRAIN_GRID = [(r, c) for r in (0.08, 0.5, 0.92) for c in (0.06, 0.5, 0.94)]
EXTRA_TRAIN = [(0.3, 0.28), (0.3, 0.72), (0.7, 0.28), (0.7, 0.72)]
VALIDATE = [(0.2, 0.5), (0.5, 0.25), (0.5, 0.75), (0.8, 0.5)]


def target_points(rect) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """(training, validation) targets in global coords for a rect (x, y, w, h)."""
    x, y, w, h = rect
    f = lambda rc: (x + rc[1] * w, y + rc[0] * h)  # noqa: E731
    order = [4, 0, 2, 8, 6, 1, 5, 7, 3]           # centre first, then corners, then edges
    train = [f(TRAIN_GRID[i]) for i in order] + [f(p) for p in EXTRA_TRAIN]
    return train, [f(p) for p in VALIDATE]


@dataclass
class PointSamples:
    target: tuple[float, float]
    feats: list = field(default_factory=list)
    times: list = field(default_factory=list)

    def usable(self, settle_s=0.25):
        """Drop the first moments (eye still arriving) and feature outliers."""
        if not self.feats:
            return np.zeros((0, 0))
        t0 = self.times[0]
        X = np.array([f for f, t in zip(self.feats, self.times) if t - t0 >= settle_s])
        if len(X) < 4:
            X = np.array(self.feats)
        med = np.median(X, axis=0)
        d = np.linalg.norm((X - med) / (np.std(X, axis=0) + 1e-6), axis=1)
        keep = d <= np.percentile(d, 85) if len(X) >= 6 else np.ones(len(X), bool)
        return X[keep]


GRADES = [(70, "Excellent", "Tracking should be steady."),
          (110, "Good", "Tracking should work well."),
          (170, "Fair", "Works with larger text. Recalibrating in better light may help."),
          (1e9, "Poor", "Highlighting will be unreliable. Try again: face the camera, "
                        "light your face from the front, and keep your head still.")]


@dataclass
class Calibration:
    """A trained gaze model plus everything needed to judge and reuse it."""
    model: object                         # eyetrax BaseModel (pickles with sklearn)
    screen_name: str
    screen_rect: tuple                    # x, y, w, h (global logical)
    error_px: float                       # median validation error, logical px
    error_y_px: float                     # vertical part, the one that matters for lines
    feat_mean: np.ndarray
    feat_std: np.ndarray
    created: float = field(default_factory=time.time)
    version: int = 1

    @property
    def grade(self):
        for lim, name, advice in GRADES:
            if self.error_px <= lim:
                return name, advice
        return GRADES[-1][1:]

    @property
    def drift_sigma(self) -> float:
        """Slow error level to assume while reading (px)."""
        return float(min(60.0, max(10.0, 0.6 * self.error_y_px)))

    def pose_quality(self, feats: np.ndarray) -> float:
        """0..1: how close the head pose is to the one used for calibration."""
        z = np.abs((feats[-3:] - self.feat_mean[-3:]) / (self.feat_std[-3:] + 0.02))
        return float(np.exp(-0.5 * max(0.0, float(z.max()) - 2.0) ** 2))

    def predict(self, feats) -> tuple[float, float]:
        x, y = self.model.predict(np.asarray([feats]))[0]
        return float(x), float(y)

    # -- persistence ------------------------------------------------------
    def save(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as fh:
            pickle.dump(self, fh)
        tmp.replace(path)

    @staticmethod
    def load(path: Path) -> "Calibration | None":
        try:
            with Path(path).open("rb") as fh:
                c = pickle.load(fh)
            return c if isinstance(c, Calibration) else None
        except Exception:
            return None


def make_model():
    from eyetrax.models import create_model     # light import: no camera / mediapipe
    return create_model("ridge")


def fit(train: list[PointSamples], validate: list[PointSamples], screen_name: str, screen_rect,
        model_factory=make_model, min_points: int = 9) -> Calibration:
    """Train on `train`, score on `validate`, then retrain on everything."""
    def stack(points):
        Xs, Ys = [], []
        for p in points:
            X = p.usable()
            if len(X):
                Xs.append(X)
                Ys.append(np.tile(p.target, (len(X), 1)))
        if not Xs:
            return np.zeros((0, 0)), np.zeros((0, 2))
        return np.vstack(Xs), np.vstack(Ys)

    good_train = [p for p in train if len(p.usable()) >= 4]
    if len(good_train) < min_points:
        raise ValueError(f"Only {len(good_train)} of {len(train)} targets had a clear view of your eyes.")
    X, Y = stack(good_train)
    m = model_factory()
    m.train(X, Y)

    errs, errs_y = [], []
    for p in validate:
        Xv = p.usable()
        if len(Xv) < 3:
            continue
        pred = np.median(m.predict(Xv), axis=0)
        errs.append(float(np.hypot(*(pred - np.array(p.target)))))
        errs_y.append(float(abs(pred[1] - p.target[1])))
    if not errs:
        raise ValueError("The check points could not be measured. Keep looking at each dot until it disappears.")

    Xa, Ya = stack(good_train + [p for p in validate if len(p.usable()) >= 3])
    final = model_factory()
    final.train(Xa, Ya)
    return Calibration(final, screen_name, tuple(screen_rect), float(np.median(errs)),
                       float(np.median(errs_y)), Xa.mean(axis=0), Xa.std(axis=0))
