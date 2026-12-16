#!/usr/bin/env bash
# Build "Line Highlighter.app" and a .dmg on macOS (Apple Silicon or Intel).
#   ./packaging/build_macos.sh            # unsigned (ad-hoc signed) build
#   SIGN_ID="Developer ID Application: You (TEAMID)" ./packaging/build_macos.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3.12}
$PY -m venv .build-venv
source .build-venv/bin/activate
pip install -q --upgrade pip
pip install -q --only-binary=:all: -e ".[dev]"
python packaging/fetch_face_model.py
python packaging/make_icons.py
iconutil -c icns packaging/build_assets/LineHighlighter.iconset -o packaging/build_assets/LineHighlighter.icns
python -m pytest -q
rm -rf build dist
pyinstaller --noconfirm packaging/linehighlighter.spec
APP="dist/Line Highlighter.app"
# Camera access requires a signature; ad-hoc works locally, Developer ID for distribution.
codesign --force --deep --options runtime --entitlements packaging/entitlements.plist \
         --sign "${SIGN_ID:--}" "$APP"
"$APP/Contents/MacOS/LineHighlighter" --selftest
VERSION=$(python -c "import linehighlighter; print(linehighlighter.__version__)")
DMG="dist/LineHighlighter-$VERSION-macOS-$(uname -m).dmg"
STAGE=$(mktemp -d)
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "Line Highlighter" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
echo "Built: $DMG"
echo "To notarize: xcrun notarytool submit \"$DMG\" --keychain-profile <profile> --wait && xcrun stapler staple \"$DMG\""
