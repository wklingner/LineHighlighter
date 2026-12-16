"""Owns the pipeline and is the only thing the UI talks to.

    engine (thread) --GazeSample--> GazeFilter --> ReadingEstimator --> Overlay
    scanner (thread) --Layout------------------------^

Every module behind this class is replaceable: engines implement
tracking.base.GazeEngine, the scanner only needs a `grab()` callable.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, fields

from PySide6.QtCore import QObject, QPointF, QRectF, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from . import paths, permissions
from .capture.scanner import ScanWorker
from .capture.screens import MssGrabber, pick_screen
from .core.gaze_filter import GazeFilter, GazeSample
from .core.reading import PRECISE, ReadingEstimator, ReadingParams, ReadingStatus, Tuning
from .core.states import ReadingState as S
from .settings import Settings
from .tracking.base import EngineStatus
from .tracking.calibration import Calibration

log = logging.getLogger(__name__)

NO_TEXT = "No text found on this screen yet. Open something to read."
NO_CAPTURE_MAC = ("Can't see the screen. Allow Screen Recording for Line Highlighter in "
                  "System Settings › Privacy & Security, then restart the app.")


@dataclass
class AppStatus:
    running: bool = False
    state: S = S.IDLE
    message: str = ""
    hint: str = ""
    engine: EngineStatus = EngineStatus.STOPPED
    engine_message: str = ""
    eye_tracking: bool = True            # False in mouse mode
    calibration: Calibration | None = None
    confidence: float = 0.0
    line_index: int | None = None
    lines_on_screen: int = 0
    overlay_visible: bool = True
    error: bool = False
    fps: float = 0.0
    noise_px: float = 0.0
    scan_ms: float = 0.0
    capture_excluded: bool = False


class Controller(QObject):
    status_changed = Signal(object)          # AppStatus
    calibration_needed = Signal()

    def __init__(self, settings: Settings, settings_file=None, grab_factory=None, engine_factory=None):
        super().__init__()
        self.settings = settings.clamped()
        self.settings_file = settings_file or paths.settings_path()
        self._grab_factory = grab_factory or (lambda geo, dpr: MssGrabber(geo, dpr))
        self._engine_factory = engine_factory or self._default_engine
        self.app = QGuiApplication.instance()
        self.screen = pick_screen(self.app, self.settings.display)
        self.capture_dpr = self.screen.devicePixelRatio()
        self.calibration = Calibration.load(paths.calibration_path(self.screen.name()))
        self.filter = GazeFilter(self.settings.smoothing)
        self.estimator = ReadingEstimator(self._reading_params())
        self._configure_reading()
        self.engine = None
        self.status = AppStatus(overlay_visible=self.settings.overlay_visible,
                                calibration=self.calibration)
        from .ui.overlay import Overlay      # local import keeps core importable headless
        self.overlay = Overlay(self.screen.geometry())
        self._apply_style()
        g = self.screen.geometry()
        self.scanner = ScanWorker(self._grab_factory((g.x(), g.y(), g.width(), g.height()), self.capture_dpr),
                                  g.width(), self.settings.scan_ms)
        self.scanner.layout_ready.connect(self._on_layout)
        self.scanner.failed.connect(self._on_capture_failed)
        self._tick = QTimer(self)
        self._tick.setInterval(50)
        self._tick.timeout.connect(self._on_tick)
        self._last_emit = 0.0
        self._calibrating = False
        self._empty_since = None

    # ================================================================ lifecycle
    def _default_engine(self, settings: Settings):
        if settings.source == "mouse":
            from .tracking.mouse_engine import MouseEngine
            return MouseEngine()
        from .tracking.eyetrax_engine import EyeTraxEngine
        return EyeTraxEngine(settings.camera_index, self.calibration)

    def start(self):
        if self.status.running:
            return
        if permissions.screen_recording_granted() is False:
            permissions.request_screen_recording()
        self.status.running = True
        self.status.error = False
        self.filter.reset()
        self.estimator.reset()
        self._ensure_engine()
        self.scanner.force_rescan()
        if not self.scanner.isRunning():
            self.scanner.start()
        if self.settings.overlay_visible:
            self.overlay.show()
        self._tick.start()
        self._set(S.STARTING, "Starting…")
        if self.settings.source == "eyetrax" and self.calibration is None:
            self.calibration_needed.emit()

    def stop(self):
        self.status.running = False
        self._tick.stop()
        self._stop_engine()
        self.scanner.stop()
        self.overlay.clear()
        self.overlay.hide()
        self._set(S.IDLE, "Press Start when you're ready to read.")

    def toggle(self):
        self.stop() if self.status.running else self.start()

    def shutdown(self):
        self._tick.stop()
        self._stop_engine()
        self.scanner.stop()
        self.overlay.close()

    def _ensure_engine(self):
        if self.engine is None:
            self.engine = self._engine_factory(self.settings)
            self.engine.signals.sample.connect(self._on_sample)
            self.engine.signals.status.connect(self._on_engine_status)
            self.status.eye_tracking = self.engine.is_eye_tracker
            self.engine.start()

    def _stop_engine(self):
        eng, self.engine = self.engine, None
        if eng is not None:
            try:
                eng.signals.sample.disconnect(self._on_sample)
                eng.signals.status.disconnect(self._on_engine_status)
            except (RuntimeError, TypeError):
                pass
            eng.stop()
        self.status.engine = EngineStatus.STOPPED

    # ================================================================ calibration
    def begin_calibration(self):
        """Prepare for the calibration window. Returns the running engine."""
        if self.settings.source != "eyetrax":
            self.update(source="eyetrax")
        self._calibrating = True
        self.overlay.hide()
        self._ensure_engine()
        self.engine.set_collecting(True)
        self.engine.want_preview = True
        self._set(S.CALIBRATING, "Calibrating…")
        return self.engine

    def end_calibration(self, cal: Calibration | None):
        self._calibrating = False
        if self.engine is not None:
            self.engine.set_collecting(False)
            self.engine.want_preview = False
        if cal is not None:
            cal.save(paths.calibration_path(self.screen.name()))
            self.calibration = cal
            self.status.calibration = cal
            if self.engine is not None and hasattr(self.engine, "set_calibration"):
                self.engine.set_calibration(cal)
            self._configure_reading()
            self.estimator.reset()
            self.filter.reset()
            log.info("calibration saved: error %.0f px (%s)", cal.error_px, cal.grade[0])
        if self.status.running:
            if self.settings.overlay_visible:
                self.overlay.show()
            self._set(S.TRACKING, "")
        else:
            self._stop_engine()
            self._set(S.IDLE, "Press Start when you're ready to read.")

    # ================================================================ events
    def _on_engine_status(self, st: EngineStatus, msg: str):
        self.status.engine, self.status.engine_message = st, msg
        log.info("engine: %s %s", st.value, msg)
        if self._calibrating:
            return self._emit(force=True)
        if st in (EngineStatus.CAMERA_ERROR, EngineStatus.ERROR):
            self.status.error = True
            self.overlay.clear()
            self._set(S.ERROR, msg)
        elif st == EngineStatus.NEEDS_CALIBRATION:
            self._set(S.TRACKING, msg)
            self.calibration_needed.emit()
        elif st == EngineStatus.NO_FACE:
            self.estimator.engine_lost(time.monotonic())
            self._render(self.estimator.status())
        elif st == EngineStatus.LOADING:
            self._set(S.STARTING, msg)
        else:
            self._emit(force=True)

    def _to_capture(self, gx, gy):
        g = self.screen.geometry()
        return (gx - g.x()) * self.capture_dpr, (gy - g.y()) * self.capture_dpr

    def _on_sample(self, s: GazeSample):
        if not self.status.running or self._calibrating:
            return
        x, y = self._to_capture(s.x, s.y)
        st = None
        out = self.filter.push(GazeSample(s.t, x, y, s.quality, s.blink))
        for g in out:
            st = self.estimator.update(g)
        if self.settings.show_gaze_dot and not s.blink:
            g0 = self.screen.geometry()
            self.overlay.add_raw(QPointF(s.x - g0.x(), s.y - g0.y()), rejected=not out)
        if st is not None:
            self._render(st)

    def _on_tick(self):
        if not self._calibrating:
            self._render(self.estimator.tick(time.monotonic()))

    def _on_layout(self, layout, shift, dpr):
        if abs(dpr - self.capture_dpr) > 0.01:
            self.capture_dpr = dpr
        self.status.lines_on_screen = len(layout)
        self.status.scan_ms = self.scanner.last_scan_ms
        now = time.monotonic()
        self._empty_since = (self._empty_since or now) if not layout.lines else None
        self.estimator.set_layout(layout, shift, now)
        self._render(self.estimator.status())

    def _on_capture_failed(self, msg):
        self.status.error = True
        self._set(S.ERROR, NO_CAPTURE_MAC if permissions.is_mac() else msg)

    # ================================================================ output
    def _render(self, st: ReadingStatus):
        if not self.status.running or self._calibrating or self.status.error:
            return
        s = self.settings
        if st.line is None:
            self.overlay.clear()
        else:
            d = self.capture_dpr
            ln = st.line
            x0, x1 = ln.x0, ln.x1
            if s.span == "near" and st.focus_x is not None:
                half = max(0.18 * (x1 - x0), 7 * ln.height)
                c = min(max(st.focus_x, x0 + half), x1 - half)
                x0, x1 = max(x0, c - half), min(x1, c + half)
            self.overlay.set_rect(QRectF(x0 / d, ln.y0 / d, (x1 - x0) / d, ln.height / d))
            if st.state in (S.TRACKING_LOST, S.GLANCING_AWAY):
                strength = 0.4
            elif s.fade_when_unsure:
                strength = 0.45 + 0.55 * min(1.0, max(0.0, (st.confidence - 0.15) / 0.5))
            else:
                strength = 1.0
            self.overlay.set_strength(strength)
        if s.show_gaze_dot:
            self._render_diagnostics(st)
        elif self.overlay.dot is not None or self.overlay.hud:
            self.overlay.clear_diagnostics()
        self.status.confidence = st.confidence
        self.status.line_index = st.line_index
        self.status.noise_px = self.filter.sigma / self.capture_dpr
        self.status.fps = getattr(self.engine, "fps", 0.0) if self.engine else 0.0
        self.status.capture_excluded = self.overlay.excluded_from_capture
        msg = ""
        if not self.status.eye_tracking:
            msg = "Following your mouse pointer."
        if self.status.lines_on_screen == 0 and self._empty_since and time.monotonic() - self._empty_since > 3:
            msg = NO_TEXT
        self.status.state = st.state
        self.status.message = msg
        self._emit()

    def _render_diagnostics(self, st: ReadingStatus):
        d = self.capture_dpr
        if st.gaze is not None:
            self.overlay.dot = QPointF(st.gaze[0] / d, st.gaze[1] / d)
        ev = self.estimator.evidence
        evp = QPointF(ev[0] / d, ev[1] / d) if ev is not None else None
        n = self.status.lines_on_screen
        from .core.states import LABELS
        if st.line_index is not None:
            line = f"Line reader: line {st.line_index + 1} of {n} · {st.certainty:.0%} sure · {LABELS.get(st.state, '')}"
        else:
            line = f"Line reader: no line chosen yet · {LABELS.get(st.state, '')}"
        ru = self.estimator.runner_up()
        runner = f"Next most likely: line {ru[0] + 1} ({ru[1]:.0%})" if ru and n else "Next most likely: –"
        jitter = self.filter.sigma / d
        drift = st.bias_y / d
        hud = ["DIAGNOSTICS   (Settings › Eye tracker to turn off)",
               "●  red = EyeTrax raw guess     ○  grey = rejected spike",
               "◯  blue = smoothed gaze     ◆  white = what the line reader uses",
               line, runner,
               f"Tracker jitter ±{jitter:.0f} pt  ·  drift correction {drift:+.0f} pt  ·  "
               f"{self.status.fps:.0f} fps"]
        ms = self.overlay.mac_state
        if ms is not None:
            yes = lambda v: "yes" if v else "NO"  # noqa: E731
            hud.append(f"macOS: on this desktop {yes(ms.get('on_active_space'))} · "
                       f"menu-bar app {yes(ms.get('menu_bar_app'))} · level {ms.get('level')}")
        self.overlay.set_diagnostics(evp, hud)

    def _set(self, state, message):
        self.status.state, self.status.message = state, message
        self._emit(force=True)

    def _emit(self, force=False):
        now = time.monotonic()
        if force or now - self._last_emit > 0.2:
            self._last_emit = now
            self.status_changed.emit(self.status)

    # ================================================================ settings
    def _configure_reading(self):
        """Eyes are noisy and need patience; a mouse pointer is exact and shouldn't wait."""
        precise = self.settings.source == "mouse"
        self.estimator.configure(self._reading_params(), PRECISE if precise else Tuning())
        self.filter.configure(0.0 if precise else self.settings.smoothing)
        self.filter.prior_sigma = 8.0 if precise else 45.0

    def _reading_params(self):
        s = self.settings
        if s.source == "mouse":
            return ReadingParams(sensitivity=s.sensitivity, glance_sensitivity=s.glance_sensitivity,
                                 drift_correction=False, drift_sigma=2.0 * self.capture_dpr)
        drift = self.calibration.drift_sigma * self.capture_dpr if self.calibration else 20.0 * self.capture_dpr
        return ReadingParams(sensitivity=s.sensitivity, glance_sensitivity=s.glance_sensitivity,
                             drift_correction=s.drift_correction, drift_sigma=drift)

    def update(self, **changes):
        old = self.settings
        for k, v in changes.items():
            setattr(self.settings, k, v)
        self.settings = self.settings.clamped()
        self.settings.save(self.settings_file)
        s = self.settings
        self._apply_style()
        self._configure_reading()
        self.scanner.interval_ms = s.scan_ms
        if "overlay_visible" in changes:
            self.set_overlay_visible(s.overlay_visible)
        if "display" in changes:
            self._retarget_screen()
        if "show_in_dock" in changes:
            from .ui import macos
            self.overlay.menu_bar_mode = not s.show_in_dock
            macos.set_menu_bar_app(not s.show_in_dock)
            macos.activate_app()
        if {"source", "camera_index"} & changes.keys() and self.engine is not None:
            running = self.status.running
            self._stop_engine()
            if running:
                self._ensure_engine()
        self.status.overlay_visible = s.overlay_visible
        self._emit(force=True)
        return old

    def set_overlay_visible(self, on: bool):
        if self.settings.overlay_visible != on:
            self.settings.overlay_visible = on
            self.settings.save(self.settings_file)
        self.status.overlay_visible = on
        if on and self.status.running:
            self.overlay.show()
        else:
            self.overlay.hide()
        self._emit(force=True)

    def reset_settings(self):
        d = Settings()
        vals = {f.name: getattr(d, f.name) for f in fields(Settings)}
        vals["first_run"] = self.settings.first_run
        self.update(**vals)

    def _retarget_screen(self):
        self.screen = pick_screen(self.app, self.settings.display)
        g = self.screen.geometry()
        self.capture_dpr = self.screen.devicePixelRatio()
        self.overlay.place(g)
        self.scanner.retarget(self._grab_factory((g.x(), g.y(), g.width(), g.height()), self.capture_dpr),
                              g.width())
        self.calibration = Calibration.load(paths.calibration_path(self.screen.name()))
        self.status.calibration = self.calibration
        if self.engine is not None and hasattr(self.engine, "set_calibration"):
            self.engine.set_calibration(self.calibration)
        self.estimator.reset(keep_layout=False)

    def _apply_style(self):
        s = self.settings
        self.overlay.set_style(s.style, s.color, s.opacity, s.padding, s.radius, s.anim_ms)
