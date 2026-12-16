# PyInstaller spec: `pyinstaller packaging/linehighlighter.spec` from the repo root.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ASSETS = ROOT / "packaging" / "build_assets"
sys.path.insert(0, str(ROOT / "src"))
from linehighlighter import __version__  # noqa: E402

datas = collect_data_files("mediapipe") + collect_data_files("eyetrax")
face = ASSETS / "face_landmarker.task"
if face.exists():
    datas.append((str(face), "."))            # found via sys._MEIPASS at run time
else:
    print("WARNING: face_landmarker.task not bundled; the app will download it on first use.")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=collect_dynamic_libs("mediapipe"),
    datas=datas,
    hiddenimports=collect_submodules("eyetrax") + collect_submodules("linehighlighter")
    + ["sklearn.linear_model", "sklearn.preprocessing", "sklearn.svm", "screeninfo", "mss"],
    excludes=["tkinter", "pyvirtualcam", "pytest", "PyInstaller",
              "PySide6.QtWebEngineCore", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml",
              "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtSql", "PySide6.QtTest",
              "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtNetworkAuth", "PySide6.QtSpatialAudio"],
    noarchive=False,
    module_collection_mode={"eyetrax": "py"},   # eyetrax discovers its models by listing its folder
)
pyz = PYZ(a.pure)
icon_win = str(ASSETS / "icon.ico") if (ASSETS / "icon.ico").exists() else None
icon_mac = str(ASSETS / "LineHighlighter.icns") if (ASSETS / "LineHighlighter.icns").exists() else None

exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LineHighlighter",
          console=False, icon=icon_win, upx=False,
          codesign_identity=None, entitlements_file=str(ROOT / "packaging" / "entitlements.plist")
          if sys.platform == "darwin" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="LineHighlighter", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(
        coll, name="Line Highlighter.app", icon=icon_mac, bundle_identifier="app.linehighlighter",
        version=__version__,
        info_plist={
            "CFBundleName": "Line Highlighter",
            "CFBundleDisplayName": "Line Highlighter",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "NSCameraUsageDescription": "Line Highlighter uses your camera to see where you are "
                                        "looking on the screen. Video never leaves this Mac.",
            "NSAppleEventsUsageDescription": "Not used.",
        },
    )
