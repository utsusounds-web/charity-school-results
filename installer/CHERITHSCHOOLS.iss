; CHERITH SCHOOLS offline installer (Inno Setup 6+)
; Build with installer\build_installer.ps1 on a Windows build machine.

#define AppName "CHERITH SCHOOLS"
#define AppVersion "1.2.1"
#define AppPublisher "Storytellers Nigeria"
#define AppExe "CHERITHSCHOOLS.exe"

[Setup]
AppId={{2E9B6F41-7C4D-4B2A-9F61-5A3E8D0C1B77}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\release
OutputBaseFilename=CHERITHSCHOOLS_Setup
SetupIconFile=..\build_schoolresult.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
DisableWelcomePage=no
LicenseFile=..\documentation\LICENSE.txt
InfoBeforeFile=..\documentation\INSTALL_NOTES.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut to the control panel"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\CHERITHSCHOOLS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\pg\*"; DestDir: "{app}\postgres"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\installer\*.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "..\documentation\*"; DestDir: "{app}\documentation"; Flags: ignoreversion recursesubdirs

[InstallDelete]
; Remove the executable and shortcuts of previous series after an in-place upgrade.
Type: files; Name: "{app}\SchoolResult.exe"
Type: filesandordirs; Name: "{commonprograms}\SchoolResult"
Type: files; Name: "{autodesktop}\SchoolResult.lnk"
Type: files; Name: "{app}\CharitySchoolResults.exe"
Type: filesandordirs; Name: "{commonprograms}\Charity School Results"
Type: files; Name: "{autodesktop}\Charity School Results.lnk"

[Icons]
Name: "{group}\{#AppName} Control Panel"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\Administrator guide"; Filename: "{app}\documentation\ADMINISTRATOR_GUIDE.txt"
Name: "{group}\Teacher guide"; Filename: "{app}\documentation\TEACHER_GUIDE.txt"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open the CHERITH SCHOOLS control panel"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\uninstall_windows.ps1"" -RemoveData {code:GetRemoveData}"; Flags: runhidden waituntilterminated; RunOnceId: "SchoolResultCleanup"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\postgres"
Type: filesandordirs; Name: "{app}\installer"
Type: filesandordirs; Name: "{app}\documentation"

[Code]
var
  RemoveData: Integer;
  WaitResult: Integer;
  InstallFailure: String;

function RunStep(const FileName, Params, StatusText: String): Boolean;
var
  Code: Integer;
begin
  Result := False;
  if InstallFailure <> '' then
    Exit;
  if Assigned(WizardForm) then
    WizardForm.StatusLabel.Caption := StatusText;
  if Exec(FileName, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
    Result := True
  else
  begin
    InstallFailure := StatusText + ' (exit code ' + IntToStr(Code) + ')';
    Log('CHERITH SCHOOLS install step failed: ' + InstallFailure);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  App, Pwsh: String;
begin
  if CurStep = ssInstall then
  begin
    { Stop the previous version so files and the PostgreSQL binary can be replaced. }
    Exec('schtasks.exe', '/End /TN "SchoolResult Server"', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Exec('schtasks.exe', '/End /TN "SchoolResult Daily Backup"', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Exec('taskkill.exe', '/IM CHERITHSCHOOLS.exe /F', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Exec('taskkill.exe', '/IM CharitySchoolResults.exe /F', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Exec('taskkill.exe', '/IM SchoolResult.exe /F', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Exec('sc.exe', 'stop SchoolResultPostgreSQL', '', SW_HIDE, ewWaitUntilTerminated, WaitResult);
    Sleep(3000);
  end;
  if CurStep = ssPostInstall then
  begin
    App := ExpandConstant('{app}');
    Pwsh := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
    RunStep(App + '\{#AppExe}', '--provision --pg-bin "' + App + '\postgres\bin" --https-port 443', 'Creating the CHERITH SCHOOLS configuration...');
    RunStep(Pwsh, '-NoProfile -ExecutionPolicy Bypass -File "' + App + '\installer\install_postgres.ps1" -AppDir "' + App + '"', 'Initializing the private PostgreSQL database...');
    RunStep(App + '\{#AppExe}', '--migrate', 'Preparing database tables...');
    RunStep(App + '\{#AppExe}', '--collect-static', 'Installing interface files...');
    RunStep(App + '\{#AppExe}', '--make-certs', 'Creating the school''s local HTTPS certificate...');
    RunStep(Pwsh, '-NoProfile -ExecutionPolicy Bypass -File "' + App + '\installer\configure_windows.ps1" -AppDir "' + App + '" -HttpsPort 443', 'Configuring firewall, certificate trust and auto-start...');
    RunStep(App + '\{#AppExe}', '--wait-health', 'Checking that the server answers...');
    if InstallFailure <> '' then
      SuppressibleMsgBox('CHERITH SCHOOLS could not finish its installation:' + #13#10 + #13#10 +
        InstallFailure + #13#10 + #13#10 +
        'Details are in C:\ProgramData\SchoolResult\logs. Correct the problem and run the installer again.',
        mbCriticalError, MB_OK, IDOK);
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if InstallFailure <> '' then
    Result := 1
  else
    Result := 0;
end;

function InitializeUninstall(): Boolean;
begin
  RemoveData := 0;
  if MsgBox('Remove all CHERITH SCHOOLS school data as well?' + #13#10 + #13#10 +
            'That deletes students, scores, report cards, users and every backup in ' +
            'C:\ProgramData\SchoolResult. It cannot be undone.' + #13#10 + #13#10 +
            'Choose No to uninstall the program and keep the school data for later.',
            mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    RemoveData := 1;
  Result := True;
end;

function GetRemoveData(Param: String): String;
begin
  Result := IntToStr(RemoveData);
end;
