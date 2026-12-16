"""macOS privacy-permission helpers. Return None when unknown / not macOS."""
import ctypes
import subprocess
import sys

SCREEN_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
CAMERA_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera"


def is_mac() -> bool:
    return sys.platform == "darwin"


def _cg():
    if sys.platform != "darwin":
        return None
    try:
        return ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    except OSError:
        return None


def screen_recording_granted():
    cg = _cg()
    if cg is None or not hasattr(cg, "CGPreflightScreenCaptureAccess"):
        return None
    cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    return bool(cg.CGPreflightScreenCaptureAccess())


def request_screen_recording():
    cg = _cg()
    if cg is not None and hasattr(cg, "CGRequestScreenCaptureAccess"):
        cg.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
        cg.CGRequestScreenCaptureAccess()


def open_privacy_pane(url):
    if sys.platform == "darwin":
        subprocess.Popen(["open", url])
    elif sys.platform.startswith("win"):
        subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:privacy-webcam"], shell=False)
