# Build LineHighlighter for Windows 10/11 and (if Inno Setup is installed) an installer.
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
py -3.12 -m venv .build-venv
.\.build-venv\Scripts\Activate.ps1
pip install -q --upgrade pip
pip install -q --only-binary=:all: -e ".[dev]"
python packaging\fetch_face_model.py
python packaging\make_icons.py
python -m pytest -q
if (Test-Path build) { Remove-Item -Recurse -Force build }
if (Test-Path dist) { Remove-Item -Recurse -Force dist }
pyinstaller --noconfirm packaging\linehighlighter.spec
& dist\LineHighlighter\LineHighlighter.exe --selftest
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (Test-Path $iscc) {
    $ver = python -c "import linehighlighter; print(linehighlighter.__version__)"
    & $iscc "/DAppVersion=$ver" packaging\installer.iss
    Write-Host "Installer written to dist\"
} else {
    Write-Host "Inno Setup not found: zip dist\LineHighlighter instead, or install Inno Setup 6 for an installer."
}
