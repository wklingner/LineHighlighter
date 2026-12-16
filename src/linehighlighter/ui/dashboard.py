"""Main window: a grid of large tiles.

    +-------------------+-------------+-------------+
    |   Start / Stop    |  Show/hide  |             |
    +-------------------+-------------+   Colour    |
    |   Status          |  Settings   |   (circle)  |
    +-------------------+-------------+-------------+
    |   Eye tracker     |  Calibrate  |   Camera    |
    |   (mode: eyes/mouse)            |             |
    +-------------------+-------------+-------------+
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QMenu, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget, QWidgetAction)

from .. import __version__
from ..core.states import HINTS, LABELS, ReadingState as S
from ..settings import COLORS
from ..tracking.base import EngineStatus
from . import theme
from .swatches import ColorSwatches

DOT = {S.READING: theme.OK, S.LINE_TRANSITION: theme.OK, S.SCROLLING: theme.OK,
       S.PAUSED: theme.SILVER, S.TRACKING: theme.SILVER, S.SEARCHING: theme.WARN,
       S.GLANCING_AWAY: theme.SILVER, S.TRACKING_LOST: theme.WARN, S.ERROR: theme.BAD,
       S.IDLE: theme.SLATE, S.STARTING: theme.SILVER, S.CALIBRATING: theme.SILVER}

ENGINE_TEXT = {
    EngineStatus.STOPPED: ("Off", theme.SLATE),
    EngineStatus.LOADING: ("Starting…", theme.SILVER),
    EngineStatus.READY: ("Connected", theme.OK),
    EngineStatus.NEEDS_CALIBRATION: ("Needs calibration", theme.WARN),
    EngineStatus.NO_FACE: ("Can't see your face", theme.WARN),
    EngineStatus.CAMERA_ERROR: ("Camera problem", theme.BAD),
    EngineStatus.ERROR: ("Problem", theme.BAD),
}

TILE_STYLE = f"""
QPushButton#tile {{ border:1px solid {theme.SLATE}; border-radius:14px; background:#151d22;
                    text-align:left; padding:14px 16px; }}
QPushButton#tile:hover {{ border-color:{theme.SILVER}; background:#1a2329; }}
QPushButton#tile:pressed {{ background:#202b31; }}
QPushButton#tile:checked {{ background:#151d22; color:{theme.INK}; border-color:{theme.SLATE}; }}
QPushButton#tile:checked:hover {{ border-color:{theme.SILVER}; }}
QPushButton#hero {{ border:none; border-radius:14px; background:{theme.INK}; color:{theme.NIGHT};
                    font-size:20px; font-weight:700; }}
QPushButton#hero:hover {{ background:{theme.MIST}; }}
QPushButton#heroStop {{ border:2px solid {theme.INK}; border-radius:14px; background:{theme.NIGHT};
                        color:{theme.INK}; font-size:20px; font-weight:700; }}
QLabel#brand {{ font-size:17px; font-weight:700; letter-spacing:1px; }}
QLabel#tileMain {{ font-size:16px; font-weight:600; }}
QPushButton#heroStop:hover {{ background:#1a2329; }}
QFrame#statusTile {{ border:1px solid {theme.SLATE}; border-radius:14px; background:#151d22; }}
QPushButton#seg {{ border:1px solid {theme.SLATE}; padding:5px 10px; border-radius:0; font-size:12px; }}
QPushButton#seg:checked {{ background:{theme.INK}; color:{theme.NIGHT}; border-color:{theme.INK}; }}
QPushButton#segL {{ border:1px solid {theme.SLATE}; padding:5px 0; font-size:12px; min-width:64px;
                    border-top-left-radius:6px; border-bottom-left-radius:6px;
                    border-top-right-radius:0; border-bottom-right-radius:0; }}
QPushButton#segL:checked {{ background:{theme.INK}; color:{theme.NIGHT}; border-color:{theme.INK}; }}
QPushButton#segR {{ border:1px solid {theme.SLATE}; padding:5px 0; font-size:12px; min-width:64px;
                    border-top-right-radius:6px; border-bottom-right-radius:6px;
                    border-top-left-radius:0; border-bottom-left-radius:0; }}
QPushButton#segR:checked {{ background:{theme.INK}; color:{theme.NIGHT}; border-color:{theme.INK}; }}
"""


TILE_H = 112


def _ago(ts):
    d = time.time() - ts
    if d < 3600:
        return "just now" if d < 120 else f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return f"{int(d // 86400)} days ago"


class Tile(QPushButton):
    """A large clickable tile with a small caption, a main line and an optional detail line."""

    def __init__(self, caption: str, icon_painter=None, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.icon_painter = icon_painter
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        self.cap = QLabel(caption.upper())
        self.cap.setObjectName("tiny")
        self.main = QLabel()
        self.main.setObjectName("tileMain")
        self.main.setWordWrap(True)
        self.detail = QLabel()
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        for w in (self.cap, self.main, self.detail):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.cap)
        lay.addStretch(1)
        lay.addWidget(self.main)
        lay.addWidget(self.detail)
        self.setMinimumSize(QSize(150, TILE_H))
        self.setAccessibleName(caption)

    def set_text(self, main: str, detail: str = ""):
        self.main.setText(main)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.icon_painter:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            self.icon_painter(p, QRectF(self.width() - 44, 12, 28, 24))
            p.end()


def paint_eye(p: QPainter, r: QRectF):
    p.setPen(QPen(QColor(theme.MIST), 2))
    p.setBrush(Qt.NoBrush)
    c = r.center()
    p.drawEllipse(QRectF(r.left(), c.y() - 8, r.width(), 16))
    p.setBrush(QColor(theme.MIST))
    p.drawEllipse(c, 4.5, 4.5)


def paint_eye_off(p: QPainter, r: QRectF):
    paint_eye(p, r)
    p.setPen(QPen(QColor(theme.NIGHT), 5))
    p.drawLine(int(r.left() + 3), int(r.bottom() - 2), int(r.right() - 3), int(r.top() + 2))
    p.setPen(QPen(QColor(theme.MIST), 2))
    p.drawLine(int(r.left() + 3), int(r.bottom() - 2), int(r.right() - 3), int(r.top() + 2))


def paint_gear(p: QPainter, r: QRectF):
    import math
    c = r.center()
    p.setPen(QPen(QColor(theme.MIST), 3.2, Qt.SolidLine, Qt.FlatCap))
    for k in range(8):                     # teeth
        a = k * math.pi / 4
        p.drawLine(int(c.x() + 8 * math.cos(a)), int(c.y() + 8 * math.sin(a)),
                   int(c.x() + 12 * math.cos(a)), int(c.y() + 12 * math.sin(a)))
    p.setPen(QPen(QColor(theme.MIST), 2))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(c, 8, 8)
    p.drawEllipse(c, 3, 3)


def paint_target(p: QPainter, r: QRectF):
    p.setPen(QPen(QColor(theme.MIST), 2))
    p.setBrush(Qt.NoBrush)
    c = r.center()
    p.drawEllipse(c, 11, 11)
    p.setBrush(QColor(theme.MIST))
    p.drawEllipse(c, 3, 3)


def paint_camera(p: QPainter, r: QRectF):
    p.setPen(QPen(QColor(theme.MIST), 2))
    p.setBrush(Qt.NoBrush)
    body = QRectF(r.left(), r.top() + 8, r.width() - 9, 16)
    p.drawRoundedRect(body, 3, 3)
    p.drawLine(int(body.right()), int(body.center().y()), int(r.right()), int(body.top() + 2))
    p.drawLine(int(body.right()), int(body.center().y()), int(r.right()), int(body.bottom() - 2))


class ColorTile(QPushButton):
    """Big tile with a circle of the current highlight colour; click to choose."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Highlight colour")
        self.setToolTip("Choose the highlight colour")
        self.color = QColor(theme.SILVER)
        self.opacity = 0.35
        self.setMinimumSize(QSize(170, 2 * TILE_H + 12))

    def set_color(self, color: str, opacity: float):
        self.color, self.opacity = QColor(color), opacity
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        px = f.pixelSize() if f.pixelSize() > 0 else 13
        f.setPixelSize(px)
        small = QFont(f)
        small.setPixelSize(10)
        small.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        p.setFont(small)
        p.setPen(QColor(theme.SILVER))
        p.drawText(QRectF(16, 12, self.width() - 32, 18), Qt.AlignLeft, "HIGHLIGHT COLOUR")
        # the circle
        d = max(48.0, min(104.0, self.width() - 64, self.height() - 132))
        circle = QRectF((self.width() - d) / 2, 40, d, d)
        p.setPen(QPen(QColor(theme.SLATE), 1.5))
        p.setBrush(self.color)
        p.drawEllipse(circle)
        # colour name
        name = next((k for k, v in COLORS.items() if v.upper() == self.color.name().upper()), "Custom")
        big = QFont(f)
        big.setPixelSize(16)
        big.setBold(True)
        p.setFont(big)
        p.setPen(QColor(theme.INK))
        p.drawText(QRectF(16, circle.bottom() + 8, self.width() - 32, 22), Qt.AlignHCenter, name)
        # preview: how the highlight looks over a line of text
        line = QRectF(16, self.height() - 40, self.width() - 32, 22)
        c = QColor(self.color)
        c.setAlphaF(max(0.15, self.opacity))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(line, 5, 5)
        p.setFont(f)
        p.setPen(QColor(theme.INK))
        p.drawText(line, Qt.AlignCenter, "Sample text")
        p.end()


class Dashboard(QWidget):
    open_settings = Signal()
    calibrate = Signal()
    closed = Signal()

    def closeEvent(self, e):
        super().closeEvent(e)
        self.closed.emit()

    def __init__(self, controller):
        super().__init__()
        self.c = controller
        self.setWindowTitle("Line Highlighter")
        self.setWindowIcon(theme.app_icon())
        self.setStyleSheet(theme.STYLE + TILE_STYLE)
        self.setMinimumWidth(760)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 14)
        root.setSpacing(14)

        g = QGridLayout()
        g.setSpacing(12)

        # row 1 -------------------------------------------------------------
        self.start_btn = QPushButton("Start reading")
        self.start_btn.setObjectName("hero")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setMinimumHeight(TILE_H)
        self.start_btn.clicked.connect(self.c.toggle)
        g.addWidget(self.start_btn, 0, 0)

        self.show_tile = Tile("Highlight", paint_eye)
        self.show_tile.setCheckable(True)
        self.show_tile.toggled.connect(self.c.set_overlay_visible)
        g.addWidget(self.show_tile, 0, 1)

        self.color_tile = ColorTile()
        self.color_tile.clicked.connect(self._choose_color)
        g.addWidget(self.color_tile, 0, 2, 2, 1)

        # row 2 -------------------------------------------------------------
        status = QFrame()
        status.setObjectName("statusTile")
        sl = QVBoxLayout(status)
        sl.setContentsMargins(16, 12, 16, 12)
        sl.setSpacing(4)
        cap = QLabel("STATUS")
        cap.setObjectName("tiny")
        self.state_lbl = QLabel()
        self.state_lbl.setObjectName("tileMain")
        self.state_lbl.setAccessibleName("Reading status")
        self.hint_lbl = QLabel()
        self.hint_lbl.setObjectName("muted")
        self.hint_lbl.setWordWrap(True)
        self.conf_row = QWidget()
        conf_row = QHBoxLayout(self.conf_row)
        conf_row.setContentsMargins(0, 0, 0, 0)
        self.conf_lbl = QLabel("CONFIDENCE")
        self.conf_lbl.setObjectName("tiny")
        self.conf_bar = QProgressBar()
        self.conf_bar.setRange(0, 100)
        self.conf_bar.setTextVisible(False)
        self.conf_bar.setFixedHeight(6)
        conf_row.addWidget(self.conf_lbl)
        conf_row.addWidget(self.conf_bar, 1)
        sl.addWidget(cap)
        sl.addStretch(1)
        sl.addWidget(self.state_lbl)
        sl.addWidget(self.hint_lbl)
        sl.addWidget(self.conf_row)
        status.setMinimumHeight(TILE_H)
        g.addWidget(status, 1, 0)

        self.settings_tile = Tile("Settings", paint_gear)
        self.settings_tile.set_text("Adjust", "Style, speed, startup")
        self.settings_tile.clicked.connect(self.open_settings.emit)
        g.addWidget(self.settings_tile, 1, 1)

        # row 3 -------------------------------------------------------------
        eye = QFrame()
        eye.setObjectName("statusTile")
        el = QVBoxLayout(eye)
        el.setContentsMargins(16, 12, 16, 12)
        el.setSpacing(6)
        top = QHBoxLayout()
        ecap = QLabel("EYE TRACKER")
        ecap.setObjectName("tiny")
        top.addWidget(ecap)
        top.addStretch(1)
        self.eye_icon = _IconLabel(paint_eye)
        top.addWidget(self.eye_icon)
        el.addLayout(top)
        el.addStretch(1)
        self.eng_lbl = QLabel()
        self.eng_lbl.setObjectName("tileMain")
        el.addWidget(self.eng_lbl)
        mode = QHBoxLayout()
        mode.setSpacing(0)
        mcap = QLabel("MODE   ")
        mcap.setObjectName("tiny")
        self.mode_eyes = QPushButton("Eyes")
        self.mode_eyes.setObjectName("segL")
        self.mode_mouse = QPushButton("Mouse")
        self.mode_mouse.setObjectName("segR")
        for b, src in ((self.mode_eyes, "eyetrax"), (self.mode_mouse, "mouse")):
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, src=src: self._set_mode(src))
        self.mode_eyes.setToolTip("Follow your eyes with the webcam")
        self.mode_mouse.setToolTip("Follow the mouse pointer (not eye tracking), for trying the app")
        mode.addWidget(mcap)
        mode.addWidget(self.mode_eyes)
        mode.addWidget(self.mode_mouse)
        mode.addStretch(1)
        el.addLayout(mode)
        eye.setMinimumHeight(TILE_H)
        g.addWidget(eye, 2, 0)

        self.cal_tile = Tile("Calibrate", paint_target)
        self.cal_tile.clicked.connect(self.calibrate.emit)
        g.addWidget(self.cal_tile, 2, 1)

        self.cam_tile = Tile("Camera", paint_camera)
        self.cam_tile.setToolTip("Choose which camera to use")
        self.cam_tile.clicked.connect(self._choose_camera)
        self.cam_fx = QGraphicsOpacityEffect(self.cam_tile)
        self.cam_fx.setOpacity(1.0)
        self.cam_tile.setGraphicsEffect(self.cam_fx)
        g.addWidget(self.cam_tile, 2, 2)

        g.setColumnStretch(0, 3)
        g.setColumnStretch(1, 2)
        g.setColumnStretch(2, 2)
        root.addLayout(g)

        self.details = QLabel()
        self.details.setObjectName("tiny")
        root.addWidget(self.details)

        self.c.status_changed.connect(self.show_status)
        self.show_status(self.c.status)

    # ------------------------------------------------------------ actions
    def _set_mode(self, src):
        if self.c.settings.source != src:
            self.c.update(source=src)
        self.show_status(self.c.status)

    def _choose_color(self):
        menu = QMenu(self)
        menu.setStyleSheet(theme.STYLE + f"QMenu {{ border:1px solid {theme.SLATE}; padding:10px; }}")
        sw = ColorSwatches(COLORS)
        sw.set_current(self.c.settings.color)
        act = QWidgetAction(menu)
        act.setDefaultWidget(sw)
        menu.addAction(act)
        sw.picked.connect(lambda col: (self.c.update(color=col), menu.close()))
        self._color_menu = menu            # kept for tests
        menu.popup(self.color_tile.mapToGlobal(QPoint(0, self.color_tile.height())))

    def _choose_camera(self):
        menu = QMenu(self)
        menu.setStyleSheet(theme.STYLE)
        cur = self.c.settings.camera_index
        for i in range(4):
            a = menu.addAction(f"Camera {i + 1}" + ("  (built-in, usually)" if i == 0 else ""))
            a.setCheckable(True)
            a.setChecked(i == cur)
            a.triggered.connect(lambda _=False, i=i: self.c.update(camera_index=i))
        self._camera_menu = menu
        menu.popup(self.cam_tile.mapToGlobal(QPoint(0, self.cam_tile.height())))

    # ------------------------------------------------------------ status
    def show_status(self, st):
        s = self.c.settings
        self.start_btn.setText("■   Stop" if st.running else "▶   Start reading")
        self.start_btn.setObjectName("heroStop" if st.running else "hero")
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)

        label = LABELS.get(st.state, "")
        color = DOT.get(st.state, theme.SILVER)
        self.state_lbl.setText(f"<span style='color:{color}'>●</span>&nbsp; {label}")
        hint = st.message or HINTS.get(st.state, "")
        if st.state == S.IDLE and not hint:
            hint = "Ready when you are."
        self.hint_lbl.setText(hint)
        self.hint_lbl.setVisible(bool(hint))
        active = st.running and st.state not in (S.ERROR, S.STARTING, S.IDLE)
        pct = int(round(st.confidence * 100)) if active else 0
        self.conf_bar.setValue(pct)
        self.conf_row.setVisible(active)

        self.show_tile.blockSignals(True)
        self.show_tile.setChecked(st.overlay_visible)
        self.show_tile.blockSignals(False)
        self.show_tile.set_text("Shown" if st.overlay_visible else "Hidden",
                                "Click to hide" if st.overlay_visible else "Click to show")
        self.show_tile.icon_painter = paint_eye if st.overlay_visible else paint_eye_off
        self.show_tile.update()

        self.color_tile.set_color(s.color, s.opacity)

        mouse = s.source == "mouse"
        self.mode_eyes.setChecked(not mouse)
        self.mode_mouse.setChecked(mouse)
        if mouse:
            self.eng_lbl.setText(f"<span style='color:{theme.WARN}'>Mouse mode</span>")
        else:
            text, col = ENGINE_TEXT.get(st.engine, ("–", theme.SILVER))
            if st.engine == EngineStatus.STOPPED:
                text, col = "Ready", theme.SILVER
            self.eng_lbl.setText(f"<span style='color:{col}'>{text}</span>")

        cal = st.calibration
        if mouse:
            self.cal_tile.set_text("Not needed", "Not used in mouse mode")
        elif cal is None:
            self.cal_tile.set_text(f"<span style='color:{theme.WARN}'>Calibrate now</span>", "About 30 seconds")
        else:
            grade = cal.grade[0]
            col = {"Excellent": theme.OK, "Good": theme.OK, "Fair": theme.WARN}.get(grade, theme.BAD)
            self.cal_tile.set_text(f"<span style='color:{col}'>{grade}</span>", f"{_ago(cal.created)} · click to redo")

        cam_detail = "Click to switch"
        if st.running and not mouse and st.fps:
            cam_detail = f"{st.fps:.0f} frames/s · click to switch"
        self.cam_tile.set_text(f"Camera {s.camera_index + 1}", cam_detail)
        self.cam_tile.setEnabled(not mouse)
        self.cam_fx.setOpacity(0.4 if mouse else 1.0)

        if st.running:
            parts = [f"{st.lines_on_screen} lines on screen"]
            if not mouse:
                parts.append(f"gaze jitter ±{st.noise_px:.0f} pt")
            parts.append(f"screen check {st.scan_ms:.0f} ms")
            self.details.setText("  ·  ".join(parts))
        else:
            self.details.setText(f"v{__version__}  ·  Camera and screen images stay on this computer.")


class _IconLabel(QWidget):
    def __init__(self, painter, parent=None):
        super().__init__(parent)
        self.painter = painter
        self.setFixedSize(30, 20)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.painter(p, QRectF(0, 0, 30, 20))
        p.end()
