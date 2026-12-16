"""Download MediaPipe's face_landmarker.task (needed by EyeTrax) so it can be bundled."""
import hashlib
import sys
import urllib.request
from pathlib import Path

URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/"
       "face_landmarker/float16/1/face_landmarker.task")
dst = Path(__file__).resolve().parent / "build_assets" / "face_landmarker.task"
cache = Path.home() / ".cache" / "eyetrax" / "mediapipe" / "face_landmarker.task"
dst.parent.mkdir(exist_ok=True)
if dst.exists():
    print("already present:", dst)
    sys.exit(0)
if cache.exists():
    dst.write_bytes(cache.read_bytes())
    print("copied from EyeTrax cache:", dst)
    sys.exit(0)
print("downloading", URL)
try:
    with urllib.request.urlopen(URL, timeout=60) as r:
        data = r.read()
except Exception as exc:
    sys.exit(f"Could not download the face model ({exc}). Download it manually from\n  {URL}\n"
             f"and save it as {dst}")
dst.write_bytes(data)
print(f"saved {len(data) / 1e6:.1f} MB, sha256 {hashlib.sha256(data).hexdigest()[:16]}…")
