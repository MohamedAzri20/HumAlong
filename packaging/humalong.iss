; Inno Setup script: turns dist\HumAlong into HumAlong-Setup-<version>.exe
; Build: iscc /DAppVersion=1.0.0 packaging\humalong.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6B1F3C2E-8D4A-4E7B-9A51-2C7D0F4E8B13}
AppName=HumAlong
AppVersion={#AppVersion}
AppVerName=HumAlong {#AppVersion}
AppPublisher=Mohamed Azri
AppPublisherURL=https://github.com/MohamedAzri20/HumAlong
AppSupportURL=https://github.com/MohamedAzri20/HumAlong/issues
DefaultDirName={localappdata}\Programs\HumAlong
DefaultGroupName=HumAlong
DisableProgramGroupPage=yes
; Per-user install: no admin prompt needed
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=HumAlong-Setup-{#AppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\HumAlong.exe
LicenseFile=..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\HumAlong\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\HumAlong"; Filename: "{app}\HumAlong.exe"
Name: "{group}\Uninstall HumAlong"; Filename: "{uninstallexe}"
Name: "{autodesktop}\HumAlong"; Filename: "{app}\HumAlong.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HumAlong.exe"; Description: "Start HumAlong now"; Flags: nowait postinstall skipifsilent
; Updates from inside HumAlong run silently: reopen the app afterwards
Filename: "{app}\HumAlong.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

[Code]
// Settings, saved lyrics and the GPU pack live in %APPDATA%\HumAlong: removed only if the user says yes
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if DirExists(ExpandConstant('{userappdata}\HumAlong')) then
      if MsgBox('Also delete your HumAlong settings, saved lyrics and GPU pack?',
                mbConfirmation, MB_YESNO) = IDYES then
        DelTree(ExpandConstant('{userappdata}\HumAlong'), True, True, True);
end;
