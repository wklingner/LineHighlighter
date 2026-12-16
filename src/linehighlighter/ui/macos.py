"""macOS window plumbing that Qt doesn't expose, via the Objective-C runtime (ctypes only).

Why this exists: a full-screen app on macOS gets its own Space (a separate
desktop). A window can only appear there if
  1. its app is a menu-bar ("accessory") app, not a regular Dock app,
  2. the window may join all Spaces and act as a full-screen auxiliary,
  3. it is a non-activating panel above normal windows.
Qt sets up its own values for some of these when the app starts and whenever
it re-shows a window, so they are re-checked and re-applied by a watchdog
(see Overlay) rather than set once.

Every function is a no-op returning None/False off macOS or on any error.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys

log = logging.getLogger(__name__)

IS_MAC = sys.platform == "darwin"

# AppKit constants
CAN_JOIN_ALL_SPACES = 1 << 0
STATIONARY = 1 << 4
IGNORES_CYCLE = 1 << 6
FULLSCREEN_AUXILIARY = 1 << 8
OVERLAY_BEHAVIOR = CAN_JOIN_ALL_SPACES | STATIONARY | IGNORES_CYCLE | FULLSCREEN_AUXILIARY
NONACTIVATING_PANEL = 1 << 7
STATUS_LEVEL = 25                       # NSStatusWindowLevel: above apps, below the menu-bar menus
POLICY_REGULAR, POLICY_ACCESSORY = 0, 1

_objc = None


def _lib():
    global _objc
    if _objc is None:
        lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        lib.sel_registerName.restype = ctypes.c_void_p
        lib.sel_registerName.argtypes = [ctypes.c_char_p]
        lib.objc_getClass.restype = ctypes.c_void_p
        lib.objc_getClass.argtypes = [ctypes.c_char_p]
        _objc = lib
    return _objc


def _send(obj, selector: str, restype=ctypes.c_void_p, *args):
    """objc_msgSend with an explicit prototype (required on Apple Silicon)."""
    lib = _lib()
    argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [a[0] for a in args]
    fn = ctypes.CFUNCTYPE(restype, *argtypes)(("objc_msgSend", lib))
    return fn(obj, lib.sel_registerName(selector.encode()), *[a[1] for a in args])


def _nsapp():
    return _send(_lib().objc_getClass(b"NSApplication"), "sharedApplication")


def nswindow(widget):
    if not IS_MAC:
        return None
    try:
        return _send(int(widget.winId()), "window") or None
    except Exception:
        return None


# ------------------------------------------------------------------ app
def activation_policy() -> int | None:
    if not IS_MAC:
        return None
    try:
        return int(_send(_nsapp(), "activationPolicy", ctypes.c_long))
    except Exception:
        return None


def set_menu_bar_app(on: bool) -> bool:
    """on=True: no Dock icon (needed to show over full-screen apps)."""
    if not IS_MAC:
        return False
    try:
        want = POLICY_ACCESSORY if on else POLICY_REGULAR
        ok = bool(_send(_nsapp(), "setActivationPolicy:", ctypes.c_bool, (ctypes.c_long, want)))
        log.info("macOS activation policy -> %s (%s, now %s)",
                 "menu-bar" if on else "Dock", "ok" if ok else "refused", activation_policy())
        return ok
    except Exception as exc:
        log.info("could not set activation policy: %s", exc)
        return False


def activate_app():
    if not IS_MAC:
        return
    try:
        _send(_nsapp(), "activateIgnoringOtherApps:", None, (ctypes.c_bool, True))
    except Exception as exc:
        log.info("could not activate app: %s", exc)


# ------------------------------------------------------------------ overlay window
def pin_overlay(widget) -> bool:
    """Make the overlay show on every Space, over full-screen apps, without taking focus."""
    w = nswindow(widget)
    if not w:
        return False
    try:
        _send(w, "setCollectionBehavior:", None, (ctypes.c_ulong, OVERLAY_BEHAVIOR))
        _send(w, "setLevel:", None, (ctypes.c_long, STATUS_LEVEL))
        _send(w, "setHidesOnDeactivate:", None, (ctypes.c_bool, False))
        _send(w, "setIgnoresMouseEvents:", None, (ctypes.c_bool, True))
        _send(w, "setCanHide:", None, (ctypes.c_bool, False))
        mask = int(_send(w, "styleMask", ctypes.c_ulong))
        if not mask & NONACTIVATING_PANEL:
            _send(w, "setStyleMask:", None, (ctypes.c_ulong, mask | NONACTIVATING_PANEL))
        _send(w, "orderFrontRegardless", None)
        return True
    except Exception as exc:
        log.info("could not pin overlay: %s", exc)
        return False


def overlay_state(widget) -> dict | None:
    """What macOS thinks of the overlay right now (for the watchdog and the log)."""
    w = nswindow(widget)
    if not w:
        return None
    try:
        return {
            "on_active_space": bool(_send(w, "isOnActiveSpace", ctypes.c_bool)),
            "visible": bool(_send(w, "isVisible", ctypes.c_bool)),
            "behavior_ok": int(_send(w, "collectionBehavior", ctypes.c_ulong)) & OVERLAY_BEHAVIOR == OVERLAY_BEHAVIOR,
            "level": int(_send(w, "level", ctypes.c_long)),
            "menu_bar_app": activation_policy() == POLICY_ACCESSORY,
        }
    except Exception:
        return None


def exclude_from_capture(widget) -> bool:
    """NSWindowSharingNone: keep the overlay out of our own screenshots."""
    w = nswindow(widget)
    if not w:
        return False
    try:
        _send(w, "setSharingType:", None, (ctypes.c_ulong, 0))
        return True
    except Exception:
        return False
