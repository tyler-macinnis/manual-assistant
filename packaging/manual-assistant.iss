; The Windows installer: for one user, no admin rights. scripts/package.py builds it:
;   ISCC /DAppVersion=0.4.0 packaging\manual-assistant.iss
; Only directives Inno Setup 6 and 7 share: the CI image decides which one compiles this.

#ifndef AppVersion
  #error Pass the version: ISCC /DAppVersion=0.4.0 (scripts/package.py does it)
#endif

#define AppName "Manual assistant"
#define AppExe "manual-assistant.exe"
#define AppURL "https://github.com/tyler-macinnis/manual-assistant"

[Setup]
; Never change AppId: it is how a newer installer finds the copy it replaces.
AppId={{94F71DC8-B33E-406E-877E-AD6A7DC7C39C}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Tyler MacInnis
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
; The app finds its update by this name (SETUP in manual_assistant/updates.py).
OutputBaseFilename=manual-assistant-Setup-{#AppVersion}
SetupIconFile=..\manual_assistant\web\static\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; force: when the app updates itself it is still closing as Setup starts, and a file-in-use
; prompt would be answered with Abort by /SUPPRESSMSGBOXES.
CloseApplications=force
; The app does not register for a restart; the [Run] lines below start it.
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\build\bundle\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; After a silent install, which is the app updating itself, Setup starts the app again.
Filename: "{app}\{#AppExe}"; Flags: nowait skipifnotsilent

; The library in {localappdata}\manual-assistant is left alone by install and uninstall.
