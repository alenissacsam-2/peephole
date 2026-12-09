; Inno Setup 6 script. Build via packaging\build.ps1 (passes /DMyAppVersion=x.y.z).
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0F7C1E-4D5A-4E0B-9A57-3C1D8E2F7A41}
AppName=Peephole
AppVersion={#MyAppVersion}
AppPublisher=Alen Issac Sam
AppPublisherURL=https://github.com/alenissacsam-2/peephole
AppSupportURL=https://github.com/alenissacsam-2/peephole
DefaultDirName={localappdata}\Programs\Peephole
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=peephole.ico
UninstallDisplayIcon={app}\Peephole.exe
OutputDir=..\dist
OutputBaseFilename=Peephole-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\Peephole\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\cloudflared\cloudflared.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\cloudflared\LICENSE"; DestDir: "{app}"; DestName: "cloudflared-LICENSE.txt"; Flags: ignoreversion
Source: "THIRD_PARTY.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Peephole"; Filename: "{app}\Peephole.exe"
Name: "{userdesktop}\Peephole"; Filename: "{app}\Peephole.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Peephole"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Peephole.exe"; Description: "Launch Peephole"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Peephole.exe /F"; Flags: runhidden; RunOnceId: "KillPeephole"
