#define MyVer "1.1.2"
#define MyCopyright "©2026 EX INC./STUDIO GHIBLI INC. 2026 LIMITED"
#define MyApp "Emblade Starheart™"
#define MyExe "Emblade Starheart"
[Setup]
AppId={{C1F84254-2952-4780-BA37-33F8BFAEAB9E}
AppName={#MyApp}
AppVersion={#MyVer}
AppVerName={#MyApp} {#MyVer}
AppPublisher=EX Inc./HYPERION DIGITAL
AppPublisherURL=https://github.com/Teobokki/emblade-starheart
AppCopyright={#MyCopyright}
VersionInfoVersion={#MyVer}.0
VersionInfoCompany=EX Inc.
VersionInfoCopyright={#MyCopyright}
VersionInfoProductName={#MyApp}
VersionInfoDescription={#MyApp} Setup
DefaultDirName={localappdata}\Programs\{#MyExe}
DefaultGroupName={#MyApp}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
UsePreviousPrivileges=no
UsePreviousAppDir=yes
OutputDir=dist
OutputBaseFilename=Emblade-Starheart-Setup-{#MyVer}
SetupIconFile=assets\logo.ico
WizardImageFile=assets\wizard_large.bmp,assets\wizard_large2x.bmp
WizardSmallImageFile=assets\wizard_small.bmp,assets\wizard_small2x.bmp
UninstallDisplayIcon={app}\{#MyExe}.exe
UninstallDisplayName={#MyApp}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\{#MyExe}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs uninsrestartdelete

[Icons]
Name: "{group}\{#MyApp}"; Filename: "{app}\{#MyExe}.exe"; IconFilename: "{app}\{#MyExe}.exe"
Name: "{group}\Uninstall {#MyApp}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyApp}"; Filename: "{app}\{#MyExe}.exe"; IconFilename: "{app}\{#MyExe}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyExe}.exe"; Description: "Launch {#MyApp}"; Flags: nowait postinstall skipifsilent
