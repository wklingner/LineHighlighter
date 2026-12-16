#!/usr/bin/env bash
# Build a portable Linux folder + .tar.gz (X11 desktops with a compositor).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3.12}
$PY -m venv .build-venv
source .build-venv/bin/activate
pip install -q --upgrade pip
pip install -q --only-binary=:all: -e ".[dev]"
python packaging/fetch_face_model.py || echo "WARNING: face model not bundled; it will download on first run."
python packaging/make_icons.py
QT_QPA_PLATFORM=offscreen python -m pytest -q
rm -rf build dist
pyinstaller --noconfirm packaging/linehighlighter.spec
dist/LineHighlighter/LineHighlighter --selftest
VERSION=$(python -c "import linehighlighter; print(linehighlighter.__version__)")
tar -C dist -czf "dist/LineHighlighter-$VERSION-Linux-$(uname -m).tar.gz" LineHighlighter
echo "Built dist/LineHighlighter-$VERSION-Linux-$(uname -m).tar.gz"
