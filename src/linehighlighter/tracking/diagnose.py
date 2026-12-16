"""`linehighlighter --check-camera`: find out, step by step, why eye tracking won't start.

Prints plain-language results for each stage:
  1. OpenCV installed          2. which cameras open and deliver real frames
  3. EyeTrax + face model load 4. a face is found in the camera picture
"""
from __future__ import annotations

import sys
import time


def _say(ok, text, fix=""):
    mark = {True: "OK  ", False: "FAIL", None: "--  "}[ok]
    print(f"[{mark}] {text}")
    if fix and ok is False:
        for line in fix.split("\n"):
            print(f"        → {line}")
    sys.stdout.flush()


def check_camera(index: int | None = None, seconds: float = 4.0) -> int:
    import os
    os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")       # hide OpenCV's own warnings
    os.environ.setdefault("OPENCV_VIDEOIO_DEBUG", "0")
    print("Line Highlighter camera check\n")
    try:
        import cv2
        try:
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
        except Exception:
            pass
        _say(True, f"OpenCV {cv2.__version__} is installed")
    except Exception as exc:
        _say(False, f"OpenCV is missing: {exc}", "Reinstall: .venv/bin/python -m pip install --only-binary=:all: -e .")
        return 1

    from .eyetrax_engine import bundled_face_model, open_camera
    mac_fix = ("macOS blocked the camera. Open System Preferences › Security & Privacy › Privacy › Camera\n"
               "(System Settings › Privacy & Security › Camera on newer macOS) and tick Terminal\n"
               "(or Line Highlighter), then quit Terminal completely (⌘Q) and try again.")
    busy_fix = "Close other apps that use the camera (Zoom, Teams, FaceTime, Photo Booth) and try again."

    good = None
    for i in ([index] if index is not None else range(3)):
        print(f"\nCamera {i + 1} (index {i}):")
        cap = None
        t0 = time.monotonic()
        wait = 8 if i == (index or 0) else 1.5     # permission prompt comes with the first camera
        while time.monotonic() - t0 < wait:
            cap = open_camera(i)
            if cap is not None and cap.isOpened():
                break
            time.sleep(1)
        if cap is None or not cap.isOpened():
            _say(False if i == 0 else None, "could not be opened",
                 (mac_fix + "\n" + busy_fix) if sys.platform == "darwin" else busy_fix)
            continue
        frames, black, shape = 0, 0, None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 2.0:
            ok, frame = cap.read()
            if ok and frame is not None:
                frames += 1
                shape = frame.shape
                black += int(frame[::8, ::8].mean() < 3)
        cap.release()
        if frames == 0:
            _say(False, "opened but sent no pictures", busy_fix)
        elif black == frames:
            _say(False, f"sends only black pictures ({frames} frames)",
                 mac_fix if sys.platform == "darwin" else "Check the camera cover / privacy shutter.")
        else:
            _say(True, f"works: {shape[1]}×{shape[0]}, about {frames / 2:.0f} frames per second")
            good = i if good is None else good
    if good is None:
        print("\nNo working camera found, so eye tracking can't start yet.")
        return 1

    print("\nEye tracking engine:")
    fm = bundled_face_model()
    _say(None, f"face model: {fm or 'not downloaded yet (downloads now, about 4 MB)'}")
    try:
        from eyetrax import GazeEstimator
        est = GazeEstimator(face_landmarker_model=fm)
        _say(True, "EyeTrax and the face model loaded")
    except Exception as exc:
        from .eyetrax_engine import explain_engine_error
        _say(False, "EyeTrax could not start: " + str(exc).split("\n")[0], explain_engine_error(exc))
        return 1

    print(f"\nLooking for your face with camera {good + 1} for {seconds:.0f} s, look at the screen…")
    cap = open_camera(good)
    faces = total = 0
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        ok, frame = cap.read()
        if not ok:
            continue
        total += 1
        feats, _blink = est.extract_features(frame)
        faces += feats is not None
    cap.release()
    est.close()
    share = faces / max(1, total)
    if share > 0.6:
        _say(True, f"face found in {share:.0%} of {total} pictures. Eye tracking should work.")
        print(f"\nAll good. In the app, choose Camera {good + 1} if it isn't selected already.")
        return 0
    _say(False, f"face found in only {share:.0%} of {total} pictures",
         "Sit facing the camera, about an arm's length away, with light on your face\n"
         "(not a bright window behind you).")
    return 1
