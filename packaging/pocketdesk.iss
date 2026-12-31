; PocketDesk per-machine installer (Inno Setup 6).
; Build with: ISCC.exe /DMyAppVersion=0.1.8 pocketdesk.iss

#ifndef MyAppVersion
  #define MyAppVersion "0.1.8"
#endif

#define MyAppName "PocketDesk"
#define MyAppPublisher "PocketDesk"
#define MyAppExeName "PocketDesk.exe"
#define FirewallRuleName "PocketDesk Server (installed)"

[Setup]
AppId={{B2C2B9E4-9E7A-4C1A-9E2B-3E7B6D5A1F20}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=PocketDesk-{#MyAppVersion}-Setup
SetupIconFile=pocketdesk.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Start PocketDesk when Windows starts"; GroupDescription: "Startup:"; Flags: unchecked
Name: "publicnet"; Description: "Also allow phones when Windows marks the network as Public (same subnet only)"; GroupDescription: "Network:"; Flags: unchecked
Name: "securehelper"; Description: "Enable secure desktop control (lock screen, sign-in, and UAC prompts)"; GroupDescription: "Secure desktop:"; Flags: checkedonce

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{commonstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#FirewallRuleName}"""; Flags: runhidden; StatusMsg: "Refreshing private-network firewall rule..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#FirewallRuleName}"" dir=in action=allow program=""{app}\{#MyAppExeName}"" protocol=TCP localport=8765 profile=private enable=yes"; Flags: runhidden; StatusMsg: "Adding private-network firewall rule..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#FirewallRuleName}"" dir=in action=allow program=""{app}\{#MyAppExeName}"" protocol=TCP localport=8765 profile=public remoteip=localsubnet enable=yes"; Flags: runhidden; Tasks: publicnet
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "PocketDesk"; Flags: uninsdeletevalue

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#FirewallRuleName}"""; Flags: runhidden; RunOnceId: "RemovePocketDeskFirewallRule"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""sc.exe stop PocketDeskHelper 2>$null | Out-Null; $d=(Get-Date).AddSeconds(10); while((Get-Date)-lt $d){{$s=(sc.exe query PocketDeskHelper 2>$null)-join ''; if(-not $s -or $s -match 'STOPPED'){{break}}; Start-Sleep -Milliseconds 300}}; sc.exe delete PocketDeskHelper 2>$null | Out-Null; $p=Join-Path $env:ProgramData 'PocketDesk-Helper'; if(Test-Path $p){{$i=Get-Item -LiteralPath $p -Force; if(-not ($i.Attributes -band [IO.FileAttributes]::ReparsePoint)){{Remove-Item -LiteralPath $p -Recurse -Force}}}}"""; Flags: runhidden; RunOnceId: "RemovePocketDeskHelper"

[Code]
function IsPocketDeskRunning: Boolean;
begin
  Result := CheckForMutexes('Local\PocketDeskServer');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PowerShellPath: String;
  TaskkillPath: String;
  ResultCode: Integer;
  Attempts: Integer;
  WasRunning: Boolean;
begin
  Result := '';
  PowerShellPath := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  TaskkillPath := ExpandConstant('{sys}\taskkill.exe');
  { Stop PocketDeskHelper first if installed so SCM does not hold PocketDesk.exe
    open or restart the worker while files are replaced. }
  Exec(
    PowerShellPath,
    '-NoProfile -ExecutionPolicy Bypass -Command "$s=sc.exe query PocketDeskHelper 2>$null; if($s){sc.exe stop PocketDeskHelper 2>$null|Out-Null; $d=(Get-Date).AddSeconds(10); while((Get-Date)-lt $d){if(((sc.exe query PocketDeskHelper 2>$null)-join '''') -match ''STOPPED''){break}; Start-Sleep -Milliseconds 300}}"',
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  );
  WasRunning := IsPocketDeskRunning;
  { Older builds hide to tray on WM_CLOSE instead of exiting, and PyInstaller
    one-file holds a parent + child lock on PocketDesk.exe. Stop it before
    Inno Setup replaces files so upgrades never hit Access denied (code 5). }
  Exec(TaskkillPath, '/IM {#MyAppExeName} /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if WasRunning or (ResultCode = 0) then
  begin
    Log('PocketDesk is running; waiting for exit before upgrade.');
    Attempts := 0;
    while IsPocketDeskRunning and (Attempts < 8) do
    begin
      Sleep(250);
      Attempts := Attempts + 1;
    end;
    if IsPocketDeskRunning or (ResultCode = 0) then
    begin
      Log('PocketDesk did not exit on WM_CLOSE; force-stopping process.');
      Exec(TaskkillPath, '/IM {#MyAppExeName} /T /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      Attempts := 0;
      while IsPocketDeskRunning and (Attempts < 16) do
      begin
        Sleep(250);
        Attempts := Attempts + 1;
      end;
    end;
    Sleep(500);
  end;
end;

procedure InstallAndStartHelper;
var
  ScPath: String;
  BinPath: String;
  ResultCode: Integer;
begin
  ScPath := ExpandConstant('{sys}\sc.exe');
  BinPath := '"\"' + ExpandConstant('{app}\{#MyAppExeName}') + '\" --helper-service"';
  Exec(ScPath, 'query PocketDeskHelper', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if ResultCode = 0 then
    Exec(
      ScPath,
      'config PocketDeskHelper binPath= ' + BinPath + ' obj= LocalSystem start= auto',
      '',
      SW_HIDE,
      ewWaitUntilTerminated,
      ResultCode
    )
  else
    Exec(
      ScPath,
      'create PocketDeskHelper binPath= ' + BinPath + ' obj= LocalSystem start= auto DisplayName= "PocketDesk Secure Desktop Helper"',
      '',
      SW_HIDE,
      ewWaitUntilTerminated,
      ResultCode
    );
  Exec(
    ScPath,
    'failure PocketDeskHelper reset= 86400 actions= restart/5000/restart/15000/none/0',
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  );
  Exec(ScPath, 'start PocketDeskHelper', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('securehelper') then
    InstallAndStartHelper;
end;
