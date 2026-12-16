"""Keep our own overlay out of screenshots.

Otherwise the scanner would analyse the highlight (and the dimming of
"focus" mode) it just drew. Supported natively on:
  * macOS  - NSWindow.sharingType = NSWindowSharingNone
  * Windows 10 2004+ - SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)
Elsewhere this returns False; the text detector is edge-based and tolerates
a translucent band, so detection still works, only slightly less robustly.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys

log = logging.getLogger(__name__)


def exclude_from_capture(widget) -> bool:
    try:
        wid = int(widget.winId())
        if sys.platform == "darwin":
            return _mac(wid)
        if sys.platform.startswith("win"):
            return _win(wid)
    except Exception as exc:          # never let this break the overlay
        log.info("capture exclusion unavailable: %s", exc)
    return False


def _mac(nsview_ptr: int) -> bool:
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send_id = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", objc))
    send_ulong = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(
        ("objc_msgSend", objc))
    window = send_id(nsview_ptr, objc.sel_registerName(b"window"))
    if not window:
        return False
    send_ulong(window, objc.sel_registerName(b"setSharingType:"), 0)   # NSWindowSharingNone
    return True


def _win(hwnd: int) -> bool:
    WDA_EXCLUDEFROMCAPTURE = 0x11
    ok = ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE)
    return bool(ok)


def float_over_everything(widget) -> bool:
    from ..ui.macos import pin_overlay
    return pin_overlay(widget)


def set_dock_icon(visible: bool) -> bool:
    from ..ui.macos import set_menu_bar_app
    return set_menu_bar_app(not visible)


def activate_app():
    from ..ui.macos import activate_app as _activate
    _activate()
