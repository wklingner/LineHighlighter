"""Background screen capture + text layout detection (keeps the UI thread free)."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QThread, Signal

from ..core.change import ChangeDetector
from ..core.layout import detect_layout

log = logging.getLogger(__name__)


class ScanWorker(QThread):
    # (Layout, shift (dx, dy) or None, capture px per logical px)
    layout_ready = Signal(object, object, float)
    failed = Signal(str)

    def __init__(self, grab, logical_width: float, interval_ms: int = 250, parent=None):
        super().__init__(parent)
        self.grab = grab
        self.logical_width = logical_width
        self.interval_ms = interval_ms
        self._running = False
        self._changes = ChangeDetector()
        self.last_scan_ms = 0.0
        self.generation = 0

    def retarget(self, grab, logical_width):
        """Switch display (takes effect on the next scan)."""
        self.grab, self.logical_width = grab, logical_width
        self._changes.reset()

    def force_rescan(self):
        self._changes.reset()

    def run(self):
        self._running = True
        errors = 0
        while self._running:
            t0 = time.perf_counter()
            try:
                img = self.grab()
                dpr = max(1.0, img.shape[1] / self.logical_width) if self.logical_width else 1.0
                ch = self._changes.update(img)
                if ch.changed:
                    lay = detect_layout(img, dpr=dpr)
                    self.generation += 1
                    lay.generation = self.generation
                    shift = (ch.scroll_dx, ch.scroll_dy) if ch.is_scroll else None
                    self.layout_ready.emit(lay, shift, dpr)
                errors = 0
            except Exception as exc:          # keep scanning; report persistent failure once
                errors += 1
                (log.warning if errors <= 3 else log.debug)("screen capture failed: %s", exc)
                if errors == 3:
                    self.failed.emit(f"Can't capture the screen: {exc}")
            self.last_scan_ms = (time.perf_counter() - t0) * 1000
            wait = max(40, int(self.interval_ms - self.last_scan_ms))
            for _ in range(max(1, wait // 20)):
                if not self._running:
                    break
                self.msleep(20)

    def stop(self):
        self._running = False
        self.wait(3000)
