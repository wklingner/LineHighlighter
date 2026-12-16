"""The interface every gaze engine implements.

Engines run on their own thread and talk to the app only through Qt
signals, so a different tracker (a Tobii device, a newer EyeTrax, a cloud-free
deep model) can be dropped in by writing one class.

Coordinates: `sample` carries gaze in Qt *global logical* screen
coordinates (the same space as QScreen.geometry()).
"""
from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QObject, Signal


class EngineStatus(str, Enum):
    STOPPED = "stopped"
    LOADING = "loading"
    READY = "ready"                  # camera on, face found, model available
    NEEDS_CALIBRATION = "needs_calibration"
    NO_FACE = "no_face"
    CAMERA_ERROR = "camera_error"
    ERROR = "error"


class EngineSignals(QObject):
    sample = Signal(object)          # core.gaze_filter.GazeSample (global logical coords)
    status = Signal(object, str)     # (EngineStatus, human message)
    features = Signal(float, object, bool)   # (t, feature vector | None, blink) - calibration
    preview = Signal(object)         # QImage, small camera preview (optional)


class GazeEngine:
    """Base class. Subclasses must emit `signals.status` on every state change."""

    name = "engine"
    is_eye_tracker = True            # False for stand-ins like the mouse
    supports_calibration = False

    def __init__(self):
        self.signals = EngineSignals()

    def start(self): ...

    def stop(self): ...

    def set_collecting(self, on: bool):
        """Calibration mode: emit raw features instead of (or as well as) gaze."""

    @property
    def calibrated(self) -> bool:
        return True
