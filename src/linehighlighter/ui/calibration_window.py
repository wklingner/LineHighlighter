"""Guided full-screen calibration.

Intro (camera preview, face check) -> dots -> result with a plain-language
quality grade. Everything is driven by Qt timers, so the app never blocks.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..tracking.base import EngineStatus
from ..tracking.calibration import PointSamples, fit, target_points
from . import theme

ARRIVE_S = 0.75        # dot shrinks, eye travels: nothing recorded
COLLECT_S = 1.1        # samples recorded
MIN_SAMPLES = 6


class CalibrationWindow(QWidget):
    finished = Signal(object)          # Calibration | None

    def __init__(self, engine, screen, model_factory=None):
        super().__init__()
        self.engine, self.screen = engine, screen
        self.model_factory = model_factory
        self.setWindowTitle("Calibrate – Line Highlighter")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setStyleSheet(theme.STYLE)
        self.setCursor(Qt.BlankCursor)
        g = screen.geometry()
        self.setGeometry(g)
        self.origin = QPointF(g.x(), g.y())
        train, val = target_points((g.x(), g.y(), g.width(), g.height()))
        self.points = [PointSamples(p) for p in train]
        self.n_train = len(train)
        self.points += [PointSamples(p) for p in val]
        self.idx = -1
        self.phase = "intro"
        self.phase_t0 = 0.0
        self.retried: set[int] = set()
        self.last_face = 0.0
        self.engine_ok = True
        self.result = None
        self._build_intro()
        engine.signals.features.connect(self._on_features)
        engine.signals.status.connect(self._on_engine_status)
        engine.signals.preview.connect(self._on_preview)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._step)
        self.timer.start()

    # ------------------------------------------------------------ intro / result UI
    def _build_intro(self):
        self.panel = QWidget(self)
        lay = QVBoxLayout(self.panel)
        lay.setSpacing(14)
        title = QLabel("Let's teach the app where you're looking")
        title.setObjectName("title")
        steps = QLabel(
            "1.  Sit the way you normally read, about an arm's length from the screen.\n"
            "2.  A dot will appear in different places. Look straight at it until it disappears.\n"
            "3.  Keep your head still and move only your eyes.\n\n"
            "It takes about 30 seconds. Press Esc at any time to stop.")
        steps.setObjectName("sub")
        steps.setWordWrap(True)
        self.preview = QLabel()
        self.preview.setFixedSize(240, 180)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet(f"border:1px solid {theme.SLATE}; border-radius:6px; color:{theme.SILVER};")
        self.preview.setText("Starting camera…")
        self.face = QLabel("Looking for your face…")
        self.face.setObjectName("cardValue")
        self.face.setWordWrap(True)
        row = QHBoxLayout()
        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("primary")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(self._begin_points)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(lambda: self._finish(None))
        row.addWidget(cancel)
        row.addStretch(1)
        row.addWidget(self.start_btn)
        lay.addWidget(title)
        lay.addWidget(steps)
        prow = QHBoxLayout()
        prow.addWidget(self.preview)
        prow.addSpacing(16)
        prow.addWidget(self.face, 1)
        lay.addLayout(prow)
        lay.addLayout(row)
        self.panel.setFixedWidth(min(680, self.width() - 80))
        self.panel.adjustSize()
        self._center_panel()
        self.setCursor(Qt.ArrowCursor)

    def _center_panel(self):
        self.panel.adjustSize()
        self.panel.move((self.width() - self.panel.width()) // 2, (self.height() - self.panel.height()) // 2)

    def _build_result(self, cal, error: str | None):
        self.panel.deleteLater()
        self.panel = QWidget(self)
        lay = QVBoxLayout(self.panel)
        lay.setSpacing(14)
        if cal is not None:
            grade, advice = cal.grade
            head = QLabel(f"Calibration: {grade}")
            body = QLabel(f"{advice}\n\nTypical error: about {cal.error_px:.0f} points on screen "
                          f"(up and down: {cal.error_y_px:.0f}). The app corrects for some of this "
                          "as you read.")
        else:
            head = QLabel("Calibration didn't work this time")
            body = QLabel(f"{error}\n\nTips: face the camera, light your face from the front "
                          "(not from behind), and look at each dot until it disappears.")
        head.setObjectName("title")
        body.setObjectName("sub")
        body.setWordWrap(True)
        row = QHBoxLayout()
        again = QPushButton("Try again")
        again.clicked.connect(self._restart)
        row.addWidget(again)
        row.addStretch(1)
        if cal is not None:
            done = QPushButton("Use this calibration")
            done.setObjectName("primary")
            done.clicked.connect(lambda: self._finish(cal))
            row.addWidget(done)
            done.setFocus()
        else:
            cancel = QPushButton("Cancel")
            cancel.clicked.connect(lambda: self._finish(None))
            row.addWidget(cancel)
        lay.addWidget(head)
        lay.addWidget(body)
        lay.addLayout(row)
        self.panel.setFixedWidth(min(620, self.width() - 80))
        self.panel.show()
        self._center_panel()
        self.setCursor(Qt.ArrowCursor)

    def _restart(self):
        for p in self.points:
            p.feats.clear()
            p.times.clear()
        self.retried.clear()
        self.panel.deleteLater()
        self.phase = "intro"
        self._build_intro()
        self.panel.show()

    # ------------------------------------------------------------ engine input
    def _on_engine_status(self, st, msg):
        if st in (EngineStatus.CAMERA_ERROR, EngineStatus.ERROR):
            self.engine_ok = False
            if self.phase == "intro":
                self.face.setText(msg)
                self.start_btn.setEnabled(False)
            else:
                self.phase = "result"
                self._build_result(None, msg)

    def _on_preview(self, img):
        if self.phase == "intro":
            from PySide6.QtGui import QPixmap
            self.preview.setPixmap(QPixmap.fromImage(img))

    def _on_features(self, t, feats, blink):
        if feats is not None:
            self.last_face = time.monotonic()
        if self.phase != "points" or feats is None or blink:
            return
        if t - self.phase_t0 >= ARRIVE_S:
            p = self.points[self.idx]
            p.feats.append(feats)
            p.times.append(t)

    # ------------------------------------------------------------ sequencing
    def _begin_points(self):
        self.panel.hide()
        self.setCursor(Qt.BlankCursor)
        self.phase = "points"
        self.idx = 0
        self.phase_t0 = time.monotonic()

    def _step(self):
        now = time.monotonic()
        if self.phase == "intro":
            seen = now - self.last_face < 0.5
            if self.engine_ok:
                self.face.setText("✓  Face found. Press Start when you're comfortable." if seen
                                  else "Looking for your face… Sit facing the camera with light on your face.")
                self.start_btn.setEnabled(seen)
        elif self.phase == "points":
            if now - self.phase_t0 >= ARRIVE_S + COLLECT_S:
                p = self.points[self.idx]
                if len(p.feats) < MIN_SAMPLES and self.idx not in self.retried:
                    self.retried.add(self.idx)        # eyes not seen: show this dot again
                    p.feats.clear()
                    p.times.clear()
                    self.phase_t0 = now
                else:
                    self.idx += 1
                    self.phase_t0 = now
                    if self.idx >= len(self.points):
                        self._compute()
        self.update()

    def _compute(self):
        self.phase = "result"
        g = self.screen.geometry()
        kw = {"model_factory": self.model_factory} if self.model_factory else {}
        try:
            cal = fit(self.points[:self.n_train], self.points[self.n_train:], self.screen.name(),
                      (g.x(), g.y(), g.width(), g.height()), **kw)
            self._build_result(cal, None)
        except Exception as exc:
            self._build_result(None, str(exc))

    def _finish(self, cal):
        if self.phase == "closed":
            return
        self.phase = "closed"
        self.timer.stop()
        for sig, slot in ((self.engine.signals.features, self._on_features),
                          (self.engine.signals.status, self._on_engine_status),
                          (self.engine.signals.preview, self._on_preview)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.result = cal
        self.finished.emit(cal)
        self.close()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "panel", None) is not None:
            self.panel.setFixedWidth(min(680, self.width() - 80))
            self._center_panel()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._finish(None)
        elif e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and self.phase == "intro" \
                and self.start_btn.isEnabled():
            self._begin_points()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        if self.phase != "closed":
            self._finish(None)
        super().closeEvent(e)

    # ------------------------------------------------------------ drawing
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.NIGHT))
        if self.phase != "points" or not (0 <= self.idx < len(self.points)):
            return
        now = time.monotonic()
        tgt = self.points[self.idx].target
        c = QPointF(tgt[0] - self.origin.x(), tgt[1] - self.origin.y())
        e = now - self.phase_t0
        if e < ARRIVE_S:
            k = e / ARRIVE_S
            r = 34 - 24 * (1 - (1 - k) ** 3)
            p.setPen(QPen(QColor(theme.SILVER), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, r, r)
        else:
            k = min(1.0, (e - ARRIVE_S) / COLLECT_S)
            p.setPen(QPen(QColor(theme.INK), 3))
            p.drawArc(QRectF(c.x() - 18, c.y() - 18, 36, 36), 90 * 16, int(-360 * 16 * k))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.INK))
        p.drawEllipse(c, 7 + math.sin(now * 8) * 1.0, 7 + math.sin(now * 8) * 1.0)
        p.setBrush(QColor(theme.NIGHT))
        p.drawEllipse(c, 2, 2)
        p.setPen(QColor(theme.SILVER))
        f = QFont()
        f.setPointSize(11)
        p.setFont(f)
        msg = f"Dot {self.idx + 1} of {len(self.points)}"
        if self.idx in self.retried:
            msg += "  ·  Couldn't see your eyes, once more please"
        p.drawText(QRectF(0, self.height() - 60, self.width(), 30), Qt.AlignCenter, msg)
