"""Background screen capture + line detection (keeps the UI thread free)."""
from __future__ import annotations

import threading

import numpy as np
from PySide6.QtCore import QThread, Signal

from .lines import detect_lines
from .mapping import measure_dpr


class MssGrabber:
    """Grabs the primary display. mss handles are thread-local, so create lazily per thread."""

    def __init__(self, monitor_index=1):
        self.monitor_index = monitor_index
        self._local = threading.local()

    def __call__(self):
        import mss
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = self._local.sct = mss.mss()
        shot = np.array(sct.grab(sct.monitors[self.monitor_index]))
        return np.ascontiguousarray(shot[:, :, :3])      # BGRA -> BGR


class ScanWorker(QThread):
    scanned = Signal(object, float)       # (lines, measured dpr)
    failed = Signal(str)

    def __init__(self, grab, screen_width_pt, interval_ms=300, parent=None):
        super().__init__(parent)
        self.grab, self.screen_width_pt = grab, screen_width_pt
        self.interval_ms = interval_ms
        self._running = True

    def run(self):
        errors = 0
        while self._running:
            try:
                img = self.grab()
                dpr = measure_dpr(img.shape[1], self.screen_width_pt)
                self.scanned.emit(detect_lines(img, dpr=dpr), dpr)
                errors = 0
            except Exception as exc:
                errors += 1
                if errors == 3:
                    self.failed.emit(f"Screen capture failed: {exc}")
            self.msleep(max(50, int(self.interval_ms)))

    def stop(self):
        self._running = False
        self.wait(3000)
