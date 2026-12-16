; Inno Setup script for the Windows installer (called by build_windows.ps1)
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
[Setup]
AppName=Line Highlighter
AppVersion={#AppVersion}
AppPublisher=Line Highlighter
DefaultDirName={autopf}\Line Highlighter
DefaultGroupName=Line Highlighter
OutputDir=..\dist
OutputBaseFilename=LineHighlighter-{#AppVersion}-Windows-Setup
SetupIconFile=build_assets\icon.ico
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
WizardStyle=modern

[Files]
Source: "..\dist\LineHighlighter\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Line Highlighter"; Filename: "{app}\LineHighlighter.exe"
Name: "{userdesktop}\Line Highlighter"; Filename: "{app}\LineHighlighter.exe"; Tasks: desktopicon
Name: "{userstartup}\Line Highlighter"; Filename: "{app}\LineHighlighter.exe"; Tasks: startup

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Open Line Highlighter when I sign in"; Flags: unchecked

[Run]
Filename: "{app}\LineHighlighter.exe"; Description: "Open Line Highlighter"; Flags: nowait postinstall skipifsilent
