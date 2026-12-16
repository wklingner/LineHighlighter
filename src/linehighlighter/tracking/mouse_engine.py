"""Mouse pointer as a stand-in gaze source (for trying the app without a camera).

Clearly labelled everywhere as *not* eye tracking.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCursor

from ..core.gaze_filter import GazeSample
from .base import EngineStatus, GazeEngine


class MouseEngine(GazeEngine):
    name = "Mouse pointer"
    is_eye_tracker = False

    def __init__(self, hz: int = 30):
        super().__init__()
        self._timer = QTimer()
        self._timer.setInterval(int(1000 / hz))
        self._timer.timeout.connect(self._tick)

    def start(self):
        self._timer.start()
        self.signals.status.emit(EngineStatus.READY, "Following the mouse pointer. This is not eye tracking.")

    def stop(self):
        self._timer.stop()
        self.signals.status.emit(EngineStatus.STOPPED, "")

    def _tick(self):
        p = QCursor.pos()
        self.signals.sample.emit(GazeSample(time.monotonic(), float(p.x()), float(p.y())))
