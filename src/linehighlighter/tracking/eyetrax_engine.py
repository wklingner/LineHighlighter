"""Webcam eye tracking with EyeTrax (github.com/ck-zhang/EyeTrax).

What EyeTrax actually provides (verified against v0.4.0 source):
  * GazeEstimator(face_landmarker_model=...)  - MediaPipe FaceLandmarker;
    downloads `face_landmarker.task` on first use unless a path is given
    (we bundle the file with the app so it works offline).
  * extract_features(bgr_frame) -> (features | None, blink: bool)
  * a scikit-learn regression model (`estimator.model`) with train/predict.
  * NO confidence score, so we derive one: face present, not blinking,
    and head pose close to the calibration pose.

All MediaPipe work happens on this engine's own thread.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread
from PySide6.QtGui import QImage

from ..core.gaze_filter import GazeSample
from .base import EngineStatus, GazeEngine
from .calibration import Calibration

CAMERA_HELP_MAC = ("Can't use the camera. Open System Preferences › Security & Privacy › Privacy › "
                   "Camera (System Settings › Privacy & Security › Camera on newer macOS) and tick "
                   "Line Highlighter, or Terminal if you started it from Terminal. Then restart it. "
                   "Also close other apps using the camera (Zoom, FaceTime, Photo Booth).")
CAMERA_HELP = ("Can't read the camera. Check it is connected, not used by another app, "
               "and that camera access is allowed in your privacy settings.")
NO_FACE = "Can't see your face. Sit facing the camera with light on your face."


OLD_MACOS = ("The face tracker installed here needs a newer macOS. Fix it by running this in Terminal, "
             "in the app's folder:  .venv/bin/python -m pip install \"mediapipe==0.10.15\"  "
             "then restart the app. (Updating macOS also fixes it.)")


def explain_engine_error(exc: Exception) -> str:
    """Turn low-level start-up errors into something a person can act on."""
    msg = str(exc).split("\n")[0]
    if "Symbol not found" in msg or "built for macOS" in msg or "incompatible" in msg.lower():
        return OLD_MACOS
    if "download" in msg.lower() or "urlopen" in msg.lower() or "timed out" in msg.lower():
        return ("Couldn't download the face model the first time. Check your internet connection "
                "and try again.")
    return f"The eye tracker could not start: {msg}"


def bundled_face_model() -> str | None:
    """Path of the face_landmarker.task shipped with the app, if any."""
    env = os.environ.get("EYETRAX_FACE_LANDMARKER_MODEL")
    if env and Path(env).exists():
        return env
    roots = [Path(getattr(sys, "_MEIPASS", "")), Path(__file__).resolve().parents[1] / "assets"]
    for r in roots:
        p = r / "face_landmarker.task"
        if p.exists():
            return str(p)
    cache = Path.home() / ".cache" / "eyetrax" / "mediapipe" / "face_landmarker.task"
    return str(cache) if cache.exists() else None


def open_camera(index: int):
    """Open a webcam with the best driver for this OS, falling back to the default one."""
    import cv2
    tries = []
    if sys.platform == "darwin":
        tries = [cv2.CAP_AVFOUNDATION, cv2.CAP_ANY]
    elif sys.platform.startswith("win"):
        tries = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY]
    else:
        tries = [cv2.CAP_ANY]
    cap = None
    for api in tries:
        cap = cv2.VideoCapture(index, api)
        if cap.isOpened():
            break
        cap.release()
    if cap is None or not cap.isOpened():
        return cap
    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    except Exception:
        pass
    return cap


class _Worker(QThread):
    def __init__(self, engine: "EyeTraxEngine"):
        super().__init__()
        self.e = engine

    def run(self):
        self.e._run()


class EyeTraxEngine(GazeEngine):
    name = "EyeTrax webcam"
    supports_calibration = True
    FACE_LOST_AFTER = 0.8
    OPEN_TIMEOUT = 10.0       # s to keep trying while macOS shows its permission prompt

    def __init__(self, camera_index: int = 0, calibration: Calibration | None = None,
                 estimator_factory=None, capture_factory=None):
        super().__init__()
        self.camera_index = camera_index
        self._cal = calibration
        self._lock = threading.Lock()
        self._running = False
        self._collecting = False
        self._worker: _Worker | None = None
        self._estimator_factory = estimator_factory or self._default_estimator
        self._capture_factory = capture_factory or self._default_capture
        self.want_preview = False
        self.fps = 0.0

    # ------------------------------------------------------------ public
    @property
    def calibrated(self) -> bool:
        return self._cal is not None

    @property
    def calibration(self):
        return self._cal

    def set_calibration(self, cal: Calibration | None):
        with self._lock:
            self._cal = cal

    def set_collecting(self, on: bool):
        self._collecting = on

    def start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._running = True
        self._worker = _Worker(self)
        self._worker.start()

    def stop(self):
        self._running = False
        if self._worker is not None:
            self._worker.wait(4000)
            self._worker = None
        self.signals.status.emit(EngineStatus.STOPPED, "")

    # ------------------------------------------------------------ factories
    @staticmethod
    def _default_estimator():
        from eyetrax import GazeEstimator
        return GazeEstimator(face_landmarker_model=bundled_face_model())

    def _default_capture(self):
        return open_camera(self.camera_index)

    # ------------------------------------------------------------ thread
    def _status(self, st, msg=""):
        if st != getattr(self, "_last_status", None) or msg != getattr(self, "_last_msg", None):
            self._last_status, self._last_msg = st, msg
            self.signals.status.emit(st, msg)

    def _run(self):
        help_text = CAMERA_HELP_MAC if sys.platform == "darwin" else CAMERA_HELP
        self._status(EngineStatus.LOADING, "Starting the eye tracker…")
        try:
            est = self._estimator_factory()
        except Exception as exc:          # missing model file, mediapipe import error...
            self._status(EngineStatus.ERROR, explain_engine_error(exc))
            return
        cap = self._open_with_retry()
        if cap is None:
            if self._running:
                self._status(EngineStatus.CAMERA_ERROR, help_text)
            return
        read_fails = black = 0
        last_face = time.monotonic()
        face_lost = False
        frames, fps_t0 = 0, time.monotonic()
        last_preview = 0.0
        try:
            while self._running:
                ok, frame = cap.read()
                if not ok or frame is None:
                    read_fails += 1
                    if read_fails > 40:
                        self._status(EngineStatus.CAMERA_ERROR, help_text)
                        return
                    time.sleep(0.03)
                    continue
                read_fails = 0
                black = black + 1 if not frame[::16, ::16].any() else 0
                if black > 60:            # macOS sends black frames when access is denied
                    self._status(EngineStatus.CAMERA_ERROR, help_text)
                    return
                now = time.monotonic()
                frames += 1
                if now - fps_t0 >= 2.0:
                    self.fps, frames, fps_t0 = frames / (now - fps_t0), 0, now
                if self.want_preview and now - last_preview > 0.1:
                    last_preview = now
                    self._emit_preview(frame)
                try:
                    feats, blink = est.extract_features(frame)
                except Exception as exc:
                    self._status(EngineStatus.ERROR, f"Eye tracking failed: {exc}")
                    return
                if self._collecting:
                    self.signals.features.emit(now, feats, bool(blink))
                if feats is None:
                    if now - last_face > self.FACE_LOST_AFTER and not face_lost:
                        face_lost = True
                        self._status(EngineStatus.NO_FACE, NO_FACE)
                    continue
                last_face = now
                face_lost = False
                with self._lock:
                    cal = self._cal
                if cal is None:
                    self._status(EngineStatus.NEEDS_CALIBRATION,
                                 "Calibration needed: it takes about 30 seconds.")
                    continue
                self._status(EngineStatus.READY, "")
                if blink or self._collecting:
                    continue
                try:
                    x, y = cal.predict(feats)
                    q = cal.pose_quality(feats)
                except Exception as exc:
                    self._status(EngineStatus.ERROR, f"The saved calibration doesn't fit: {exc}")
                    return
                self.signals.sample.emit(GazeSample(now, x, y, q))
        finally:
            try:
                cap.release()
            except Exception:
                pass
            close = getattr(est, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    pass

    def _open_with_retry(self):
        """The first open on macOS often fails while the permission prompt is up:
        keep trying for a few seconds instead of giving up at once."""
        deadline = time.monotonic() + self.OPEN_TIMEOUT
        while self._running:
            cap = self._capture_factory()
            if cap is not None and cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    return cap
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            if time.monotonic() >= deadline:
                return None
            self._status(EngineStatus.LOADING,
                         "Waiting for the camera… If your Mac asks for camera access, click OK.")
            time.sleep(1.0)
        return None

    def _emit_preview(self, frame):
        import cv2
        small = cv2.resize(frame, (240, 180))
        small = cv2.cvtColor(cv2.flip(small, 1), cv2.COLOR_BGR2RGB)
        img = QImage(small.data, small.shape[1], small.shape[0], small.strides[0],
                     QImage.Format_RGB888).copy()
        self.signals.preview.emit(img)
