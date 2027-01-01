; Builds the SongMerge installer. Run after building dist\SongMerge.
[Setup]
AppName=SongMerge
AppVersion=0.3.10
AppPublisher=ShadoWare
DefaultDirName={autopf}\SongMerge
DefaultGroupName=SongMerge
OutputDir=..\dist\installer
OutputBaseFilename=SongMerge-Setup-0.3.10
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\SongMerge.exe
LicenseFile=..\LICENSE
WizardStyle=modern

[Files]
Source: "..\dist\SongMerge\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\SongMerge"; Filename: "{app}\SongMerge.exe"
Name: "{autodesktop}\SongMerge"; Filename: "{app}\SongMerge.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\SongMerge.exe"; Description: "Start SongMerge"; Flags: nowait postinstall skipifsilent
