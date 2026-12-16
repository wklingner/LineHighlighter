"""Menu-bar (macOS) / system-tray (Windows, Linux) dropdown.

Everything needed while reading lives here, so the main window can stay
closed and the app keeps highlighting in every other app:

    ● Reading · confidence 82%
    ──────────
    Start reading / Stop
    ✓ Show highlight
    Colour            ▸  ● Silver ● Light … Custom…
    Follow            ▸  ✓ My eyes / Mouse pointer
    Calibrate…
    ──────────
    Open Line Highlighter
    Settings…
    Quit
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QColorDialog, QMenu, QSystemTrayIcon

from ..core.states import LABELS, ReadingState as S
from ..settings import COLORS
from . import theme

ACTIVE = {S.READING, S.LINE_TRANSITION, S.PAUSED, S.SCROLLING, S.SEARCHING, S.TRACKING}


def menu_bar_icon(running: bool) -> QIcon:
    """Monochrome icon so macOS can tint it for light and dark menu bars."""
    pm = QPixmap(44, 44)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(0, 0, 0), 3))
    p.drawLine(8, 11, 36, 11)
    p.drawLine(8, 33, 30, 33)
    if running:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0))
        p.drawRoundedRect(QRectF(4, 17, 36, 10), 3, 3)
    else:
        p.setPen(QPen(QColor(0, 0, 0), 2))
        p.drawRoundedRect(QRectF(5, 18, 34, 8), 3, 3)
    p.end()
    icon = QIcon(pm)
    icon.setIsMask(True)                    # template image: adapts to the menu bar colour
    return icon


def _dot(color: str) -> QIcon:
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(theme.SLATE), 1.5))
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(4, 4, 24, 24))
    p.end()
    return QIcon(pm)


class Tray:
    def __init__(self, controller, dashboard):
        self.c, self.d = controller, dashboard
        self.tray = QSystemTrayIcon(menu_bar_icon(False))
        self._told_about_tray = False
        menu = QMenu()

        self.status = QAction("Not running")
        self.status.setEnabled(False)
        menu.addAction(self.status)
        menu.addSeparator()

        self.run = QAction("Start reading")
        self.run.triggered.connect(controller.toggle)
        menu.addAction(self.run)
        self.show_hl = QAction("Show highlight", checkable=True)
        self.show_hl.toggled.connect(controller.set_overlay_visible)
        menu.addAction(self.show_hl)

        self.colour_menu = menu.addMenu("Colour")
        self.colour_group = QActionGroup(self.colour_menu)
        self.colour_actions = {}
        for name, hexv in COLORS.items():
            a = QAction(_dot(hexv), name, self.colour_menu, checkable=True)
            a.triggered.connect(lambda _=False, h=hexv: controller.update(color=h))
            self.colour_group.addAction(a)
            self.colour_menu.addAction(a)
            self.colour_actions[hexv.upper()] = a
        self.colour_menu.addSeparator()
        self.custom = QAction("Custom colour…", self.colour_menu, checkable=True)
        self.custom.triggered.connect(self._custom_colour)
        self.colour_group.addAction(self.custom)
        self.colour_menu.addAction(self.custom)

        self.follow_menu = menu.addMenu("Follow")
        grp = QActionGroup(self.follow_menu)
        self.follow_eyes = QAction("My eyes (webcam)", self.follow_menu, checkable=True)
        self.follow_mouse = QAction("Mouse pointer", self.follow_menu, checkable=True)
        for a, src in ((self.follow_eyes, "eyetrax"), (self.follow_mouse, "mouse")):
            grp.addAction(a)
            self.follow_menu.addAction(a)
            a.triggered.connect(lambda _=False, src=src: controller.update(source=src))

        self.diag = QAction("Show tracking diagnostics", checkable=True)
        self.diag.toggled.connect(lambda on: controller.update(show_gaze_dot=on))
        self.calib = QAction("Calibrate…")
        self.calib.triggered.connect(dashboard.calibrate.emit)
        menu.addAction(self.calib)
        menu.addAction(self.diag)
        menu.addSeparator()
        menu.addAction("Open Line Highlighter", self.open)
        menu.addAction("Settings…", dashboard.open_settings.emit)
        menu.addSeparator()
        menu.addAction("Quit Line Highlighter", QApplication.quit)
        self.menu = menu
        menu.aboutToShow.connect(lambda: self.sync(controller.status))
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Line Highlighter")
        self.tray.activated.connect(self._activated)
        controller.status_changed.connect(self.sync)
        self.sync(controller.status)
        self.tray.show()

    # ------------------------------------------------------------
    def _activated(self, reason):
        # macOS opens the menu on click by itself; elsewhere a click opens the window
        if reason == QSystemTrayIcon.Trigger and not self.menu.isVisible():
            import sys
            if sys.platform != "darwin":
                self.open()

    def open(self):
        from ..capture.exclude import activate_app
        activate_app()
        self.d.show()
        self.d.raise_()
        self.d.activateWindow()

    def window_closed(self):
        """Tell the user once that closing the window doesn't stop the app."""
        if not self._told_about_tray and self.tray.isVisible():
            self._told_about_tray = True
            self.tray.showMessage("Line Highlighter is still running",
                                  "Use the icon in the menu bar to stop, hide the highlight or change colour.",
                                  QSystemTrayIcon.Information, 4000)

    def _custom_colour(self):
        col = QColorDialog.getColor(QColor(self.c.settings.color), None, "Highlight colour")
        if col.isValid():
            self.c.update(color=col.name().upper())
        self.sync(self.c.status)

    def sync(self, st):
        s = self.c.settings
        label = LABELS.get(st.state, "")
        if st.running and st.state in ACTIVE:
            label += f"  ·  confidence {st.confidence:.0%}"
        if st.state == S.ERROR and st.message:
            label = "Problem: open the window for details"
        self.status.setText(("● " if st.running else "○ ") + label)
        self.run.setText("Stop" if st.running else "Start reading")
        self.tray.setIcon(menu_bar_icon(st.running))
        self.tray.setToolTip(f"Line Highlighter: {LABELS.get(st.state, '')}")
        self.show_hl.blockSignals(True)
        self.show_hl.setChecked(st.overlay_visible)
        self.show_hl.blockSignals(False)
        a = self.colour_actions.get(s.color.upper())
        (a or self.custom).setChecked(True)
        self.custom.setIcon(_dot(s.color) if a is None else QIcon())
        self.follow_eyes.setChecked(s.source == "eyetrax")
        self.follow_mouse.setChecked(s.source == "mouse")
        self.calib.setEnabled(s.source == "eyetrax")
        self.diag.blockSignals(True)
        self.diag.setChecked(s.show_gaze_dot)
        self.diag.blockSignals(False)
