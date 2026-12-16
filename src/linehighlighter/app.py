"""Application entry point."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import sys

from . import __version__, paths


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="linehighlighter", description="Highlights the line you are reading.")
    p.add_argument("--calibrate", action="store_true", help="open calibration at start")
    p.add_argument("--mouse", action="store_true", help="follow the mouse instead of your eyes")
    p.add_argument("--start", action="store_true", help="start tracking immediately")
    p.add_argument("--reset-settings", action="store_true", help="restore default settings")
    p.add_argument("--quit-after", type=float, default=0, help=argparse.SUPPRESS)   # smoke tests
    p.add_argument("--selftest", action="store_true", help="check the installation and exit")
    p.add_argument("--check-camera", nargs="?", const=-1, type=int, metavar="INDEX",
                   help="test the camera and eye tracker step by step, then exit")
    p.add_argument("--debug", action="store_true", help="verbose logging to the console")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p.parse_args(argv)


def setup_logging(debug=False):
    d = paths.log_dir()
    handlers = []
    try:
        d.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(d / "linehighlighter.log", maxBytes=1_000_000,
                                                             backupCount=2, encoding="utf-8"))
    except OSError:
        pass
    if debug or not getattr(sys, "frozen", False):
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _drop_opencv_qt_plugins():
    """opencv-python (pulled in by EyeTrax) points Qt at its own bundled Qt
    plugins on Linux, which crashes PySide6. Undo that before Qt starts."""
    import os
    p = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "")
    if "cv2" in p:
        os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    os.environ.pop("QT_QPA_FONTDIR", None) if "cv2" in os.environ.get("QT_QPA_FONTDIR", "") else None


def selftest() -> int:
    """Verify a (packaged) install without camera or screen: imports, models, detection."""
    import numpy as np
    checks = []
    try:
        import cv2
        from .core.layout import detect_layout
        img = np.full((200, 600, 3), 255, np.uint8)
        for i in range(3):
            cv2.putText(img, "the quick brown fox jumps", (20, 50 + 50 * i), cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, (0, 0, 0), 2)
        n = len(detect_layout(img).lines)
        checks.append(("text detection", n == 3, f"{n} lines"))
    except Exception as exc:
        checks.append(("text detection", False, str(exc)))
    try:
        import eyetrax.gaze  # noqa: F401
        import mediapipe  # noqa: F401
        from eyetrax.models import create_model
        m = create_model("ridge")
        X = np.random.default_rng(0).normal(size=(20, 6))
        m.train(X, X[:, :2])
        checks.append(("eye tracking libraries", True, f"eyetrax + mediapipe {mediapipe.__version__}"))
    except Exception as exc:
        checks.append(("eye tracking libraries", False, str(exc)))
    from .tracking.eyetrax_engine import bundled_face_model
    fm = bundled_face_model()
    checks.append(("face model", True, fm or "not bundled (downloads on first use)"))
    for name, ok, info in checks:
        print(f"{'OK ' if ok else 'FAIL'}  {name}: {info}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def main(argv=None) -> int:
    import os
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    args = parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check_camera is not None:
        from .tracking.diagnose import check_camera
        return check_camera(None if args.check_camera < 0 else args.check_camera)
    setup_logging(args.debug)
    log = logging.getLogger("linehighlighter")
    log.info("Line Highlighter %s starting (%s)", __version__, sys.platform)

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from .controller import Controller
    from .settings import Settings
    from .ui import theme
    from .ui.calibration_window import CalibrationWindow
    from .ui.dashboard import Dashboard
    from .ui.settings_dialog import SettingsDialog
    from .ui.tray import Tray

    _drop_opencv_qt_plugins()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Line Highlighter")
    app.setOrganizationName("LineHighlighter")
    app.setWindowIcon(theme.app_icon())
    has_tray = QSystemTrayIcon.isSystemTrayAvailable()
    settings_peek = Settings.load(paths.settings_path())
    menu_bar_mode = has_tray and not settings_peek.show_in_dock
    app.setQuitOnLastWindowClosed(not has_tray)

    settings = Settings() if args.reset_settings else Settings.load(paths.settings_path())
    if args.mouse:
        settings.source = "mouse"
    controller = Controller(settings)
    dash = Dashboard(controller)
    state = {"settings": None, "cal": None}

    def open_settings():
        if state["settings"] is None:
            state["settings"] = SettingsDialog(controller, dash)
        state["settings"].refresh()
        state["settings"].show()
        state["settings"].raise_()

    def calibrate():
        if state["cal"] is not None:
            return
        engine = controller.begin_calibration()
        win = CalibrationWindow(engine, controller.screen)
        state["cal"] = win

        def done(cal):
            state["cal"] = None
            controller.end_calibration(cal)
            dash.show()
        win.finished.connect(done)
        win.show()
        win.raise_()
        win.activateWindow()

    asked = {"done": False}

    def on_needs_calibration():
        if not asked["done"] and state["cal"] is None:
            asked["done"] = True
            QTimer.singleShot(300, calibrate)

    dash.open_settings.connect(open_settings)
    dash.calibrate.connect(calibrate)
    controller.calibration_needed.connect(on_needs_calibration)
    tray = Tray(controller, dash) if has_tray else None
    if tray is not None:
        dash.closed.connect(tray.window_closed)
    app.aboutToQuit.connect(controller.shutdown)

    if not (settings.start_minimized and has_tray) or settings.first_run:
        dash.show()
    if settings.first_run:
        controller.update(first_run=False)
    controller.overlay.menu_bar_mode = menu_bar_mode
    if menu_bar_mode:
        # macOS: run as a menu-bar app so the highlight can appear over full-screen
        # apps. Qt sets its own activation policy while starting up, so apply ours
        # once the event loop is running, and once more a moment later.
        from .ui import macos

        def go_menu_bar():
            if macos.set_menu_bar_app(True):
                macos.activate_app()
                if dash.isVisible():
                    dash.raise_()
        QTimer.singleShot(0, go_menu_bar)
        QTimer.singleShot(1500, lambda: macos.activation_policy() == macos.POLICY_ACCESSORY
                          or macos.set_menu_bar_app(True))
    if args.calibrate:
        QTimer.singleShot(200, calibrate)
    elif args.start or settings.start_on_launch:
        QTimer.singleShot(200, controller.start)
    if args.quit_after:
        QTimer.singleShot(int(args.quit_after * 1000), app.quit)
    return app.exec()
