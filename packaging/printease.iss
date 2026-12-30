; PrintEase 3D installer (Inno Setup 6), built by packaging\build.ps1.
; For the current user only, so Windows asks for no administrator password.
#ifndef Version
  #define Version "0.0.0"
#endif
#define Name "PrintEase 3D"

[Setup]
; never change AppId: it is how an update finds the installed copy
AppId={{6C0B7E0B-6C0C-4C53-9B53-3B1B4F0C7A52}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=mdbros0
DefaultDirName={autopf}\{#Name}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
; asked on a first install only; an update stays where the app is
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=PrintEase-3D-Setup-{#Version}
SetupIconFile=..\src\printhub\printease.ico
UninstallDisplayIcon={app}\printease.ico
UninstallDisplayName={#Name}
VersionInfoVersion={#Version}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; the app is asked to quit in PrepareToInstall
CloseApplications=no

[Messages]
SelectDirLabel3=The app goes in this folder (about 150 MB). Your models and print history stay in your own Windows profile.
SelectTasksLabel2=Choose what you want, then press Install.

[Tasks]
Name: autostart; Description: "Start with Windows (needed for phone alerts, planned prints and history)"
Name: desktopicon; Description: "Desktop shortcut"

[InstallDelete]
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\src\printhub\printease.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\python\{#Name}.exe"; Parameters: "-m printhub.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\printease.ico"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\python\{#Name}.exe"; Parameters: "-m printhub.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\printease.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#Name}"; ValueData: """{app}\python\{#Name}.exe"" -m printhub.desktop --background"; Tasks: autostart
; the app's own menu can switch it on later, so the uninstaller always removes it
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#Name}"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\python\{#Name}.exe"; Parameters: "-m printhub.desktop"; WorkingDir: "{app}"; Description: "Open {#Name}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\python\{#Name}.exe"; Parameters: "-m printhub.desktop --background"; WorkingDir: "{app}"; Flags: nowait; Check: WizardSilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"

[Code]
{ The version installed now, or empty }
function OldVersion(): String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6C0B7E0B-6C0C-4C53-9B53-3B1B4F0C7A52}_is1',
      'DisplayVersion', Result) then
    Result := '';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { first install: folder, choices. Update: one page that says what happens; the choices stay as they were }
  Result := ((PageID = wpReady) and (OldVersion() = '')) or ((PageID = wpSelectTasks) and (OldVersion() <> ''));
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Old, Verb: String;
  A, B: Int64;
begin
  Old := OldVersion();
  if (CurPageID = wpSelectTasks) then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  if (CurPageID <> wpReady) or (Old = '') then
    Exit;
  Verb := 'Update';
  if Old = '{#Version}' then
    Verb := 'Repair'
  else if StrToVersion(Old, A) and StrToVersion('{#Version}', B) and (ComparePackedVersion(A, B) > 0) then
    Verb := 'Go back';
  WizardForm.Caption := Verb + ' - {#Name}';
  WizardForm.NextButton.Caption := Verb;
  WizardForm.PageDescriptionLabel.Caption := 'Your library, history and settings stay.';
  WizardForm.ReadyLabel.Caption := 'The app closes for a moment and starts again by itself.';
  WizardForm.ReadyMemo.Visible := False;
  if Verb = 'Repair' then
    WizardForm.PageNameLabel.Caption := 'Repair {#Name} {#Version}'
  else if Verb = 'Update' then
    WizardForm.PageNameLabel.Caption := 'Update from ' + Old + ' to {#Version}'
  else
    WizardForm.PageNameLabel.Caption := 'Go back from ' + Old + ' to {#Version}';
end;

{ An update clears the app's folder, so it must be the app's own }
function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
  Found: TFindRec;
begin
  Result := True;
  if CurPageID <> wpSelectDir then
    Exit;
  Dir := WizardDirValue();
  if DirExists(Dir) and not FileExists(Dir + '\printease.ico') and FindFirst(Dir + '\*', Found) then
  begin
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := False;
    until not Result or not FindNext(Found);
    FindClose(Found);
    if not Result then
      SuppressibleMsgBox('That folder has other files in it. Choose an empty or new folder.', mbError, MB_OK, IDOK);
  end;
end;

{ True when no copy is running any more }
function QuitApp(): Boolean;
var
  Code: Integer;
  Exe: String;
begin
  Exe := ExpandConstant('{app}\python\pythonw.exe');
  Result := True;
  if FileExists(Exe) then
    Result := Exec(Exe, '-m printhub.desktop --quit', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not QuitApp() then
    Result := '{#Name} is still running. Right-click its icon next to the clock, choose Quit, then try again.';
end;

function InitializeUninstall(): Boolean;
var
  Code: Integer;
begin
  Result := QuitApp();
  if Result then
    { the phone address in Tailscale would otherwise stay on and lead nowhere }
    Exec(ExpandConstant('{app}\python\pythonw.exe'), '-m printhub.desktop --uninstall', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code)
  else
    SuppressibleMsgBox('{#Name} is still running. Right-click its icon next to the clock, choose Quit, then try again.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  Data := ExpandConstant('{localappdata}\{#Name}');
  if DirExists(Data) then
    if SuppressibleMsgBox('Also delete your {#Name} library, print history and settings?' + #13#10#13#10 +
        'Choose No to keep them for a later install.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(Data, True, True, True);
end;
