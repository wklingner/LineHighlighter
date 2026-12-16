"""Gaze sources. Both emit `gaze(x, y)` in screen points and `state(State, message)`.

* EyeTraxSource: genuine webcam eye tracking (needs calibration + camera permission).
* MouseSource:   cursor position. NOT eye tracking - a clearly-labelled fallback.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QCursor

from .state import State

CAMERA_HELP = ("Could not read from the camera. Allow camera access for your terminal / app in "
               "System Settings > Privacy & Security > Camera, and close other apps using it.")


class EyeTraxSource(QThread):
    gaze = Signal(float, float)
    state = Signal(object, str)

    FACE_LOST_AFTER = 1.5      # seconds without a face before reporting NO FACE

    def __init__(self, estimator, camera_index=0, parent=None):
        super().__init__(parent)
        self.estimator, self.camera_index = estimator, camera_index
        self._running = True

    def run(self):
        import cv2
        cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            self.state.emit(State.ERROR, CAMERA_HELP)
            return
        read_fails = black = 0
        last_face, lost, announced = time.monotonic(), False, False
        try:
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    read_fails += 1
                    if read_fails > 30:
                        self.state.emit(State.ERROR, CAMERA_HELP)
                        return
                    self.msleep(30)
                    continue
                read_fails = 0
                black = black + 1 if not frame[::16, ::16].any() else 0
                if black > 60:        # macOS delivers black frames when permission is denied
                    self.state.emit(State.ERROR, CAMERA_HELP)
                    return
                try:
                    features, blink = self.estimator.extract_features(frame)
                    now = time.monotonic()
                    if features is None:
                        if now - last_face > self.FACE_LOST_AFTER and not lost:
                            lost = True
                            self.state.emit(State.LOST, "No face detected. Face the camera in good light.")
                        continue
                    last_face = now
                    if blink:
                        continue
                    if lost or not announced:
                        lost, announced = False, True
                        self.state.emit(State.TRACKING, "")
                    x, y = self.estimator.predict([features])[0]
                    self.gaze.emit(float(x), float(y))
                except Exception as exc:           # never let a bad frame kill the app
                    self.state.emit(State.ERROR, f"Tracking failed: {exc}")
                    return
        finally:
            cap.release()

    def stop(self):
        self._running = False
        self.wait(3000)


class MouseSource(QObject):
    gaze = Signal(float, float)
    state = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def start(self):
        self._timer.start()
        self.state.emit(State.FALLBACK, "Following the mouse pointer. This is not eye tracking.")

    def stop(self):
        self._timer.stop()

    def _tick(self):
        p = QCursor.pos()
        self.gaze.emit(float(p.x()), float(p.y()))
