"""Transparent, always-on-top, click-through window that paints the highlight.

Coordinates: everything painted here is in the overlay's own logical
coordinates (the reading display's geometry). The controller converts.
"""
from __future__ import annotations

import logging
import time
from collections import deque

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..capture.exclude import exclude_from_capture
from . import macos


log = logging.getLogger(__name__)


class Overlay(QWidget):
    def __init__(self, geometry):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
                            | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setGeometry(geometry)
        self.style_name, self.color, self.opacity = "band", QColor("#FFD84D"), 0.28
        self.padding, self.radius = 3.0, 5.0
        self.strength = 1.0                       # 0..1, fades when unsure / lost
        self.dot: QPointF | None = None           # smoothed gaze (diagnostics)
        self.raw = deque(maxlen=15)                # (QPointF, time, rejected) raw EyeTrax samples
        self.evidence: QPointF | None = None       # what the line reader compares with lines
        self.hud: list[str] | None = None          # diagnostic text panel
        self.excluded_from_capture = False
        self.menu_bar_mode = True                  # macOS: run without a Dock icon (full-screen apps)
        self.mac_state: dict | None = None
        self._last_watch_ok = None
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(700)
        self._watchdog.timeout.connect(self._watch)
        self.target: QRectF | None = None
        self._rect: QRectF | None = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.excluded_from_capture:
            self.excluded_from_capture = exclude_from_capture(self)
        # Qt can reset the macOS window flags when it (re)shows a window: apply
        # them on every show, once more after Qt has finished, and keep watching
        macos.pin_overlay(self)
        QTimer.singleShot(150, lambda: macos.pin_overlay(self))
        if macos.IS_MAC and not self._watchdog.isActive():
            self._watchdog.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._watchdog.stop()

    def _watch(self):
        """macOS: make sure the highlight is on the Space being looked at (a full-screen
        app is its own Space) and that nothing has undone our window settings."""
        st = macos.overlay_state(self)
        if st is None:
            return
        if self.menu_bar_mode and not st["menu_bar_app"]:
            macos.set_menu_bar_app(True)          # Qt switched us back to a Dock app
        ok = st["on_active_space"] and st["visible"] and st["behavior_ok"] and st["level"] >= macos.STATUS_LEVEL
        if not ok:
            macos.pin_overlay(self)
            again = macos.overlay_state(self) or {}
            if self._last_watch_ok is not False:
                log.info("overlay was not showing on this desktop (%s); re-pinned -> %s", st, again)
            self.mac_state = again
        else:
            if self._last_watch_ok is False:
                log.info("overlay showing on this desktop again")
            self.mac_state = st
        self._last_watch_ok = ok

    def place(self, geometry):
        self.setGeometry(geometry)
        self.clear()

    def set_style(self, style, color, opacity, padding, radius, anim_ms):
        self.style_name, self.color, self.opacity = style, QColor(color), opacity
        self.padding, self.radius = padding, radius
        self._anim.setDuration(max(1, int(anim_ms)))
        self.update()

    def set_strength(self, s: float):
        s = max(0.0, min(1.0, s))
        if abs(s - self.strength) > 0.02:
            self.strength = s
            self.update()

    def set_dot(self, p: QPointF | None):
        self.dot = p
        self.update()

    def add_raw(self, p: QPointF, rejected: bool = False):
        self.raw.append((p, time.monotonic(), rejected))

    def set_diagnostics(self, evidence: QPointF | None, hud: list[str] | None):
        self.evidence, self.hud = evidence, hud
        self.update()

    def clear_diagnostics(self):
        self.raw.clear()
        self.dot = self.evidence = self.hud = None
        self.update()

    def clear(self):
        self._anim.stop()
        self.target = self._rect = None
        self.update()

    def set_rect(self, rect: QRectF | None):
        if rect is None:
            return self.clear()
        if self.target is not None and _close(rect, self.target):
            return
        self.target = rect
        self._anim.stop()
        if self._rect is None or self._anim.duration() <= 1:
            self._rect = rect
            self.update()
        else:
            self._anim.setStartValue(self._rect)
            self._anim.setEndValue(rect)
            self._anim.start()

    def _on_anim(self, value):
        self._rect = value
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        if self._rect is not None and self.strength > 0.01:
            band = self._rect.adjusted(-self.padding, -self.padding, self.padding, self.padding)
            alpha = self.opacity * self.strength
            if self.style_name == "underline":
                c = QColor(self.color)
                c.setAlphaF(min(1.0, alpha * 2.5))
                p.setBrush(c)
                p.drawRoundedRect(QRectF(band.left(), band.bottom() - 3, band.width(), 3), 1.5, 1.5)
            elif self.style_name == "focus":
                dim = QColor(10, 12, 16)
                dim.setAlphaF(alpha * 1.6)
                path = QPainterPath()
                path.addRect(QRectF(self.rect()))
                hole = QPainterPath()
                hole.addRoundedRect(band, self.radius, self.radius)
                p.setBrush(dim)
                p.drawPath(path.subtracted(hole))
            else:
                c = QColor(self.color)
                c.setAlphaF(alpha)
                p.setBrush(c)
                p.drawRoundedRect(band, self.radius, self.radius)
        self._paint_diagnostics(p)
        p.end()

    def _paint_diagnostics(self, p: QPainter):
        now = time.monotonic()
        for pt, t, rejected in self.raw:               # raw EyeTrax predictions, fading
            age = now - t
            if age > 0.6:
                continue
            a = 1.0 - age / 0.6
            if rejected:
                p.setPen(QPen(QColor(150, 150, 150, int(220 * a)), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(pt, 4, 4)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 59, 48, int(230 * a)))
                p.drawEllipse(pt, 4, 4)
        if self.dot is not None:                        # smoothed gaze
            p.setPen(QPen(QColor(10, 132, 255), 3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(self.dot, 11, 11)
        if self.evidence is not None:                   # line reader's view
            e = self.evidence
            poly = QPolygonF([QPointF(e.x(), e.y() - 8), QPointF(e.x() + 8, e.y()),
                              QPointF(e.x(), e.y() + 8), QPointF(e.x() - 8, e.y())])
            p.setPen(QPen(QColor(0, 0, 0, 200), 1.5))
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawPolygon(poly)
        if self.hud:
            f = QFont()
            f.setPixelSize(12)
            p.setFont(f)
            w = 440
            h = 18 * len(self.hud) + 16
            box = QRectF(16, self.height() - h - 16, w, h)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(17, 23, 27, 225))
            p.drawRoundedRect(box, 8, 8)
            p.setPen(QColor(233, 236, 236))
            for i, line in enumerate(self.hud):
                p.drawText(QRectF(box.left() + 12, box.top() + 8 + 18 * i, w - 24, 18),
                           Qt.AlignLeft | Qt.AlignVCenter, line)


def _close(a: QRectF, b: QRectF, tol=0.75):
    return (abs(a.x() - b.x()) < tol and abs(a.y() - b.y()) < tol
            and abs(a.width() - b.width()) < tol and abs(a.height() - b.height()) < tol)
