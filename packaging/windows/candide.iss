; Inno Setup script for Candide. make_installer.sh stages the app and passes these two through
; the environment.
#define AppVersion GetEnv("CANDIDE_VERSION")
#define Stage GetEnv("CANDIDE_STAGE")

[Setup]
AppId={{7B1E4C52-3D0A-4F7E-9B8C-2A6D5E1F0C93}
AppName=Candide
AppVersion={#AppVersion}
AppPublisher=PRISM-GUI
AppPublisherURL=https://github.com/PRISM-GUI/candide
DefaultDirName={autopf}\Candide
DefaultGroupName=Candide
DisableProgramGroupPage=yes
; Per-user by default (no admin prompt); the dialog offers an install for all users.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=Candide-x86_64-setup
SetupIconFile={#Stage}\candide.ico
UninstallDisplayIcon={app}\candide.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Candide"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\launch.pyw"""; WorkingDir: "{userdocs}"; IconFilename: "{app}\candide.ico"
Name: "{autodesktop}\Candide"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\launch.pyw"""; WorkingDir: "{userdocs}"; IconFilename: "{app}\candide.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-I ""{app}\launch.pyw"""; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,Candide}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Python writes __pycache__ folders after the install, which the uninstaller would otherwise leave.
Type: filesandordirs; Name: "{app}\python"
