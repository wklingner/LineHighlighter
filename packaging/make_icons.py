"""Render the app icon to PNG / ICO (and an .iconset for macOS iconutil)."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from linehighlighter.ui.theme import app_icon  # noqa: E402

out = Path(__file__).resolve().parent / "build_assets"
out.mkdir(exist_ok=True)
app = QApplication([])
icon = app_icon(1024)
iconset = out / "LineHighlighter.iconset"
iconset.mkdir(exist_ok=True)
for s in (16, 32, 64, 128, 256, 512):
    icon.pixmap(s, s).save(str(iconset / f"icon_{s}x{s}.png"))
    icon.pixmap(2 * s, 2 * s).save(str(iconset / f"icon_{s}x{s}@2x.png"))
icon.pixmap(512, 512).save(str(out / "icon.png"))
try:
    from PIL import Image
    Image.open(out / "icon.png").save(out / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
except ImportError:
    print("Pillow not installed: skipping icon.ico")
print("icons written to", out)
