"""Owns the pipeline: gaze source -> tracker <- scanner, drawing on the overlay."""
from __future__ import annotations

import time
from dataclasses import fields
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication

from . import paths, permissions
from .mapping import gaze_to_capture
from .overlay import Overlay
from .scanner import MssGrabber, ScanWorker
from .settings import Settings
from .sources import EyeTraxSource, MouseSource
from .state import State
from .tracker import LineTracker

NO_TEXT_HINT = ("No text lines found on screen. Open a document with text, and make sure "
                "Screen Recording is allowed (System Settings > Privacy & Security).")


class Controller(QObject):
    status_changed = Signal(object, str)       # (State, message)

    def __init__(self, settings: Settings, grab=None, settings_file: Path | None = None,
                 model_file: Path | None = None, debug=False):
        super().__init__()
        self.settings = settings
        self.settings_file = settings_file or paths.settings_path()
        self.model_file = model_file or paths.model_path()
        self.debug = debug
        screen = QGuiApplication.primaryScreen()
        self.screen = screen
        self.origin = (screen.geometry().x(), screen.geometry().y())
        self.dpr = screen.devicePixelRatio()
        self.tracker = LineTracker(sensitivity=settings.sensitivity)
        self.overlay = Overlay(screen.geometry())
        self.scanner = ScanWorker(grab or MssGrabber(), screen.geometry().width(), settings.rescan_ms)
        self.scanner.scanned.connect(self._on_lines)
        self.scanner.failed.connect(lambda m: self._set(State.ERROR, m))
        self.source = None
        self.estimator = None
        self.state, self.message, self.hint = State.OFF, "", ""
        self._fallback = False
        self._empty_scans = 0
        self._applied = (settings.source, settings.camera_index)
        self._apply_style()

    # ------------------------------------------------------------ lifecycle
    def start(self, force_calibrate=False):
        if self.settings.enabled and permissions.screen_recording_granted() is False:
            permissions.request_screen_recording()
        self._restart(force_calibrate)

    def shutdown(self):
        self._stop_source()
        self.scanner.stop()
        self.overlay.close()

    def set_enabled(self, enabled: bool):
        self.update(enabled=enabled)

    def _restart(self, force_calibrate=False):
        self._stop_source()
        self.tracker.clear_gaze()
        self.hint, self._empty_scans = "", 0
        if not self.settings.enabled:
            self.overlay.set_line(None, self.dpr)
            self.overlay.hide()
            self.scanner.stop()
            self._set(State.OFF, "Highlighting is off.")
            return
        if not self.scanner.isRunning():
            self.scanner._running = True
            self.scanner.start()
        self.overlay.show()
        if self.settings.source == "mouse" or self._fallback:
            return self._start_mouse()
        self._start_eyetrax(force_calibrate)

    def _start_mouse(self):
        self.source = MouseSource()
        self._wire(self.source)
        self.source.start()

    def _start_eyetrax(self, force_calibrate):
        self._set(State.STARTING, "Loading eye tracker...")
        try:
            self._ensure_estimator()
            if force_calibrate or not self.model_file.exists():
                if not self.calibrate(restart=False):
                    return
        except Exception as exc:
            return self._on_source_state(State.ERROR, f"Eye tracker could not start: {exc}")
        self.source = EyeTraxSource(self.estimator, self.settings.camera_index)
        self._wire(self.source)
        self.source.start()

    def _ensure_estimator(self):
        if self.estimator is None:
            from eyetrax import GazeEstimator      # lazy: heavy import, may download model once
            est = GazeEstimator()
            if self.model_file.exists():
                est.load_model(self.model_file)
            self.estimator = est

    def _wire(self, src):
        src.gaze.connect(self._on_gaze)
        src.state.connect(self._on_source_state)

    def _stop_source(self):
        src, self.source = self.source, None
        if src is not None:
            src.stop()
            src.deleteLater()

    # ----------------------------------------------------------- calibration
    def calibrate(self, restart=True) -> bool:
        """Run EyeTrax's 9-point calibration (blocks while its window is open)."""
        self._stop_source()
        self._fallback = False
        self._set(State.CALIBRATING, "Follow the dots with your eyes. Keep your head still.")
        self.overlay.hide()
        ok = True
        try:
            from eyetrax import run_9_point_calibration
            self._ensure_estimator()
            run_9_point_calibration(self.estimator, camera_index=self.settings.camera_index)
            self.model_file.parent.mkdir(parents=True, exist_ok=True)
            self.estimator.save_model(self.model_file)
        except (Exception, SystemExit) as exc:
            ok = False
            self._on_source_state(State.ERROR, f"Calibration failed: {exc}")
        if self.settings.enabled:
            self.overlay.show()
        if restart:
            self._restart()
        return ok

    # --------------------------------------------------------------- events
    def _on_source_state(self, state, message):
        if state == State.ERROR:
            self._stop_source()
            if self.settings.auto_fallback and self.settings.source == "eyetrax" and not self._fallback:
                self._fallback = True
                self._start_mouse()
                self._set(State.FALLBACK, f"{message} Using the mouse pointer instead (not eye tracking).")
                return
            self.overlay.set_line(None, self.dpr)
        elif state == State.LOST:
            self.overlay.set_line(None, self.dpr)
        self._set(state, message)

    def _on_gaze(self, gx, gy):
        if self.debug:
            print(f"gaze=({gx:.0f},{gy:.0f}) dpr={self.dpr:.2f}")
        x, y = gaze_to_capture(gx, gy, self.origin, self.dpr, self.settings.gaze_units)
        self.tracker.update(x, y, time.monotonic())
        self.overlay.set_line(self.tracker.current_line, self.dpr)

    def _on_lines(self, lines, dpr):
        self.dpr = dpr
        self.tracker.set_lines(lines)
        self._empty_scans = 0 if lines else self._empty_scans + 1
        hint = NO_TEXT_HINT if self._empty_scans * self.settings.rescan_ms >= 4000 else ""
        if hint != self.hint:
            self.hint = hint
            self._set(self.state, self.message)
        if self.state in (State.TRACKING, State.FALLBACK):
            self.overlay.set_line(self.tracker.current_line, self.dpr)

    # ------------------------------------------------------------- settings
    def update(self, **changes):
        for k, v in changes.items():
            setattr(self.settings, k, v)
        self.settings = self.settings.clamped()
        self.settings.save(self.settings_file)
        self._apply_style()
        self.tracker.configure(self.settings.sensitivity)
        self.scanner.interval_ms = self.settings.rescan_ms
        now = (self.settings.source, self.settings.camera_index)
        if "enabled" in changes or now != self._applied:
            self._applied = now
            self._fallback = False
            self._restart()

    def reset_settings(self):
        d = Settings()
        self.update(**{f.name: getattr(d, f.name) for f in fields(Settings)})

    def _apply_style(self):
        s = self.settings
        self.overlay.set_style(s.opacity, s.thickness, s.reading_mode, s.color)

    def _set(self, state, message):
        self.state, self.message = state, message
        text = f"{message}  {self.hint}".strip()
        self.status_changed.emit(state, text)
