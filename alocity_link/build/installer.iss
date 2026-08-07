; Alocity Link — Inno Setup installer script
;
; Wraps the PyInstaller output in a signed-able single-file installer, so a site can be
; set up without anyone copying folders by hand. Build the application first:
;
;     .\build\build_windows.ps1
;     iscc build\installer.iss
;
; The result is dist\AlocityLink-Setup-<version>.exe.

#define AppName        "Alocity Link"
#define AppVersion     "1.0.0"
#define AppPublisher   "Alocity"
#define AppURL         "https://www.alocity.com"
#define AppExe         "AlocityLink.exe"
#define ServiceName    "AlocityLink"

[Setup]
AppId={{7C0E9B62-2F41-4C4E-9E2B-1B3E5A6D7C81}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
DefaultDirName={autopf}\Alocity Link
DefaultGroupName=Alocity Link
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=AlocityLink-Setup-{#AppVersion}
SetupIconFile=..\src\alocity_link\branding\assets\alocity_link.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
; The service and its configuration live under Program Files, so installing needs elevation.
PrivilegesRequired=admin

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "installservice"; Description: "Install the Windows Service (starts at boot, restarts after a crash)"; GroupDescription: "Service:"
Name: "startservice"; Description: "Start the service now"; GroupDescription: "Service:"; Flags: unchecked

[Files]
Source: "..\dist\AlocityLink\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; Configuration, state and logs sit alongside the application, and the service account
; must be able to write to them.
Name: "{app}\logs";    Permissions: users-modify
Name: "{app}\state";   Permissions: users-modify
Name: "{app}\exports"; Permissions: users-modify

[Icons]
Name: "{group}\Alocity Link";            Filename: "{app}\{#AppExe}"
Name: "{group}\Activity log";            Filename: "{app}\logs\alocity_link.log"
Name: "{group}\Uninstall Alocity Link";  Filename: "{uninstallexe}"
Name: "{autodesktop}\Alocity Link";      Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\alocity-link.exe"; Parameters: "init"; Flags: runhidden; \
    StatusMsg: "Writing the starter configuration…"
Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -NoProfile -File ""{app}\service\install_service.ps1"" -InstallRoot ""{app}"" -NoStart"; \
    Flags: runhidden; Tasks: installservice; StatusMsg: "Registering the Windows Service…"
Filename: "sc.exe"; Parameters: "start {#ServiceName}"; Flags: runhidden; Tasks: startservice
Filename: "{app}\{#AppExe}"; Description: "Open Alocity Link"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "powershell.exe"; \
    Parameters: "-ExecutionPolicy Bypass -NoProfile -File ""{app}\service\uninstall_service.ps1"""; \
    Flags: runhidden; RunOnceId: "RemoveAlocityLinkService"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Messages]
BeveledLabel=Alocity Link — resident sync and credential automation

[Code]
// The configuration holds the Alocity access key and, once set, the vendor FTP password.
// It is never removed on uninstall: reinstalling should resume, not start over, and the
// key should not be silently discarded.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    MsgBox('config.json, state\state.json and the logs have been left in place.' + #13#10 +
           'Delete them by hand if this site is being decommissioned — config.json holds ' +
           'the Alocity access key.', mbInformation, MB_OK);
  end;
end;
