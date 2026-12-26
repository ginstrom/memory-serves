; Memory Serves installer (Inno Setup 6). Build it from the repository root, after
; "pyinstaller packaging\memoryserves.spec --noconfirm", with the version of the package:
;
;   iscc /DAppVersion=3.0.0 packaging\MemoryServes.iss
;
; Output: packaging\Output\MemoryServes-Setup-<version>.exe
;
; Upgrading 2.1.3 in place
; - AppId is "Memory Serves". 2.1.3's script set no AppId, so Inno used its AppName, which is the
;   same text. That makes this installer find the 2.1.3 uninstall entry, reuse its folder and
;   replace the entry.
; - Like 2.1.3's installer this is a 32-bit-mode installer (no ArchitecturesInstallIn64BitMode).
;   2.1.3 registered itself in the 32-bit registry view and lives in Program Files (x86). A
;   64-bit-mode installer looks in the 64-bit view, would not see it, and would install beside it.
;   The program itself (the PyInstaller bundle) is 64-bit, and that runs fine from that folder.
; - [InstallDelete] removes 2.1.3's py2exe files from {app}, by exact name. Nothing else is deleted.
; - Inno reuses 2.1.3's uninstall log (unins000.dat) and appends 3.0's records to it, so uninstalling
;   3.0 would also delete everything 2.1.3 installed, including its settings.cfg in
;   %LOCALAPPDATA%\MemoryServes. The [Code] section keeps settings.cfg across an uninstall. The other
;   2.1.3 files that go (its program files, media\, the installed files in modules\, licence files)
;   come back when 2.1.3 is installed again, which is how to roll back. The modules\*.pyo files 2.1.3
;   compiled at run time aren't in the log, so they and the modules\ folder stay.
; - A running Memory Serves is stopped by [Code] (PrepareToInstall, and the uninstall step), not by
;   Restart Manager, which can't close the tray app's hidden window: 3.0 gets a WM_CLOSE (its clean
;   Quit), anything that doesn't exit, and 2.1.3 (it has no quit hook), is ended with taskkill /F.
; - Data and logs live in {commonappdata}\Memory Serves 3. This script never deletes them, on
;   upgrade or uninstall, and never touches 2.x's data.pk / data.db / prefs, wherever they are.
;   It must never create {commonappdata}\MemoryServes: 2.1.3 uses that folder whenever it exists,
;   so after a rollback 2.1.3 would ignore its data in %LOCALAPPDATA%\MemoryServes.
;   Rolling back is "uninstall 3.0, reinstall 2.1.3".

#ifndef AppVersion
  #error AppVersion is not defined. Build with: iscc /DAppVersion=3.0.0 packaging\MemoryServes.iss
#endif

#define AppPort "8765"
#define FirewallRule "Memory Serves"

[Setup]
AppId=Memory Serves
AppName=Memory Serves
AppVersion={#AppVersion}
AppVerName=Memory Serves {#AppVersion}
AppPublisher=Ginstrom IT Solutions (GITS)
AppPublisherURL=http://felix-cat.com/
AppSupportURL=http://felix-cat.com/
AppCopyright=Copyright (c) 2008 Ginstrom IT Solutions (GITS)
DefaultDirName={autopf}\MemoryServes
DefaultGroupName=Memory Serves
DisableProgramGroupPage=yes
PrivilegesRequired=admin
UninstallDisplayName=Memory Serves
UninstallDisplayIcon={app}\memoryserves.exe
SetupIconFile=..\src\memoryserves\static\MemoryServes.ico
LicenseFile=..\LICENSE
OutputDir=Output
OutputBaseFilename=MemoryServes-Setup-{#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Ginstrom IT Solutions (GITS)
VersionInfoDescription=Memory Serves installer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; Both are on by default (no "unchecked" flag).
Name: "startup"; Description: "Start Memory Serves when I sign in to Windows"; GroupDescription: "Options:"
Name: "firewall"; Description: "Allow Felix on other computers to connect (adds a Windows Firewall rule for TCP port {#AppPort} on Private networks only. On a Public network Windows will ask you to allow Memory Serves, or other computers can't connect)"; GroupDescription: "Options:"

[Dirs]
; The server runs as the signed-in user, who must be able to write the store and the log.
; uninsneveruninstall: the uninstaller leaves these folders and everything in them.
Name: "{commonappdata}\Memory Serves 3"; Flags: uninsneveruninstall
Name: "{commonappdata}\Memory Serves 3\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\Memory Serves 3\logs"; Permissions: users-modify; Flags: uninsneveruninstall

[InstallDelete]
; 2.1.3 (py2exe) program files, each by exact name and only under {app}. The list is what a real
; 2.1.3 install put there (step 13 VM inventory), minus unins000.*, which 3.0 reuses. No wildcards, so
; nothing of 3.0's or the user's can match. They run only over a 2.x install (Legacy2x: python27.dll
; or library.zip was in {app}), so a fresh install into a folder with its own media\ or templates folder
; deletes nothing. PrepareToInstall has already stopped the running program,
; so none of these is locked. 2.1.3's settings and data are in %LOCALAPPDATA% and are not touched.
Type: files; Name: "{app}\API-MS-Win-Core-LocalRegistry-L1-1-0.dll"; Check: Legacy2x
Type: files; Name: "{app}\ClearUsers.exe"; Check: Legacy2x
Type: files; Name: "{app}\MemoryImporter.exe"; Check: Legacy2x
Type: files; Name: "{app}\MemoryServes.exe.log"; Check: Legacy2x
Type: files; Name: "{app}\MITLicense.txt"; Check: Legacy2x
Type: files; Name: "{app}\MITLicenseJ.txt"; Check: Legacy2x
Type: files; Name: "{app}\MPR.dll"; Check: Legacy2x
Type: files; Name: "{app}\MSVCP90.dll"; Check: Legacy2x
Type: files; Name: "{app}\MSVCR90.DLL"; Check: Legacy2x
Type: files; Name: "{app}\gdiplus.dll"; Check: Legacy2x
Type: files; Name: "{app}\library.zip"; Check: Legacy2x
Type: files; Name: "{app}\python27.dll"; Check: Legacy2x
Type: files; Name: "{app}\pywintypes27.dll"; Check: Legacy2x
Type: files; Name: "{app}\sqlite3.dll"; Check: Legacy2x
Type: files; Name: "{app}\w9xpopen.exe"; Check: Legacy2x
Type: files; Name: "{app}\wxbase30u_net_vc90.dll"; Check: Legacy2x
Type: files; Name: "{app}\wxbase30u_vc90.dll"; Check: Legacy2x
Type: files; Name: "{app}\wxmsw30u_adv_vc90.dll"; Check: Legacy2x
Type: files; Name: "{app}\wxmsw30u_core_vc90.dll"; Check: Legacy2x
Type: files; Name: "{app}\wxmsw30u_html_vc90.dll"; Check: Legacy2x
Type: files; Name: "{app}\_ctypes.pyd"; Check: Legacy2x
Type: files; Name: "{app}\_hashlib.pyd"; Check: Legacy2x
Type: files; Name: "{app}\_socket.pyd"; Check: Legacy2x
Type: files; Name: "{app}\_sqlite3.pyd"; Check: Legacy2x
Type: files; Name: "{app}\_ssl.pyd"; Check: Legacy2x
Type: files; Name: "{app}\_win32sysloader.pyd"; Check: Legacy2x
Type: files; Name: "{app}\bz2.pyd"; Check: Legacy2x
Type: files; Name: "{app}\edist.pyd"; Check: Legacy2x
Type: files; Name: "{app}\lxml.etree.pyd"; Check: Legacy2x
Type: files; Name: "{app}\lxml.objectify.pyd"; Check: Legacy2x
Type: files; Name: "{app}\markupsafe._speedups.pyd"; Check: Legacy2x
Type: files; Name: "{app}\normalizer.pyd"; Check: Legacy2x
Type: files; Name: "{app}\perfmon.pyd"; Check: Legacy2x
Type: files; Name: "{app}\pyexpat.pyd"; Check: Legacy2x
Type: files; Name: "{app}\select.pyd"; Check: Legacy2x
Type: files; Name: "{app}\servicemanager.pyd"; Check: Legacy2x
Type: files; Name: "{app}\simplejson._speedups.pyd"; Check: Legacy2x
Type: files; Name: "{app}\sqlalchemy.cprocessors.pyd"; Check: Legacy2x
Type: files; Name: "{app}\sqlalchemy.cresultproxy.pyd"; Check: Legacy2x
Type: files; Name: "{app}\unicodedata.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32api.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32event.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32evtlog.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32gui.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32pipe.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32service.pyd"; Check: Legacy2x
Type: files; Name: "{app}\win32wnet.pyd"; Check: Legacy2x
Type: files; Name: "{app}\wx._controls_.pyd"; Check: Legacy2x
Type: files; Name: "{app}\wx._core_.pyd"; Check: Legacy2x
Type: files; Name: "{app}\wx._gdi_.pyd"; Check: Legacy2x
Type: files; Name: "{app}\wx._misc_.pyd"; Check: Legacy2x
Type: files; Name: "{app}\wx._windows_.pyd"; Check: Legacy2x
; 2.1.3's copies of the web files (3.0 serves them from inside the program folder), and the
; shortcuts of its two extra programs (replaced by "memoryserves-cli reset-admin", "import-legacy", "export").
Type: filesandordirs; Name: "{app}\media"; Check: Legacy2x
Type: filesandordirs; Name: "{app}\templates"; Check: Legacy2x
Type: files; Name: "{group}\Clear Users.lnk"; Check: Legacy2x
Type: files; Name: "{group}\Memory Importer.lnk"; Check: Legacy2x

[Files]
Source: "..\dist\MemoryServes\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Memory Serves"; Filename: "{app}\memoryserves.exe"; WorkingDir: "{app}"
Name: "{group}\Memory Serves Manual"; Filename: "{app}\_internal\manual\index.html"
Name: "{group}\Uninstall Memory Serves"; Filename: "{uninstallexe}"
; {commonstartup}, not {userstartup}: Setup runs elevated, and when a standard user's UAC prompt
; is answered by another administrator, {userstartup} would be that administrator's folder.
; --no-browser: signing in starts the server quietly. A second copy (another signed-in user)
; finds the first one on the port and exits.
Name: "{commonstartup}\Memory Serves"; Filename: "{app}\memoryserves.exe"; Parameters: "--no-browser"; WorkingDir: "{app}"; Tasks: startup

[Run]
; Delete first so a reinstall or upgrade never leaves two rules. A missing rule is not an error.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#FirewallRule}"""; Flags: runhidden; Tasks: firewall
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#FirewallRule}"" dir=in action=allow protocol=TCP localport={#AppPort} profile=private"; Flags: runhidden; Tasks: firewall
Filename: "{app}\memoryserves.exe"; Description: "Launch Memory Serves"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#FirewallRule}"""; Flags: runhidden; RunOnceId: "DeleteFirewallRule"

[Code]
const
  WM_CLOSE = $0010;
  { The tray app's hidden window (memoryserves.tray WINDOW_CLASS and WINDOW_TITLE). }
  TrayWindowClass = 'MemoryServesTray';
  TrayWindowTitle = 'MemoryServesTray';
  { 3.0's tray app and 2.1.3's server share this name (Windows file names ignore case). }
  ServerExe = 'memoryserves.exe';
  CliExe = 'memoryserves-cli.exe';

function FindWindowW(lpClassName, lpWindowName: String): LongInt; external 'FindWindowW@user32.dll stdcall';
function PostMessageW(hWnd: LongInt; Msg: LongInt; wParam: LongInt; lParam: LongInt): LongInt; external 'PostMessageW@user32.dll stdcall';

function IsListed(const ImageName: String): Boolean;
var
  ResultCode: Integer;
begin
  { find.exe exits 0 when tasklist's output names the program. Full paths: where
    NoDefaultCurrentDirectoryInExePath is set, cmd.exe skips its current folder (the system folder
    here), and another find.exe (Git's, Cygwin's) may come first on PATH. Then every program would
    look stopped. }
  Result := Exec(ExpandConstant('{sys}\cmd.exe'),
    ExpandConstant('/C {sys}\tasklist.exe /NH /FI "IMAGENAME eq ') + ImageName +
    ExpandConstant('" | {sys}\find.exe /I "') + ImageName + '" >nul',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

{ True when the program file in the install folder can't be opened for writing, as while it runs.
  A read-only file counts too: better to stop with a message than to go on over a running server. }
function IsInUse(const ImageName: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  if FileExists(ExpandConstant('{app}\') + ImageName) then
  try
    Stream := TFileStream.Create(ExpandConstant('{app}\') + ImageName, fmOpenReadWrite or fmShareDenyNone);
    Stream.Free;
  except
    Result := True;
  end;
end;

{ "Not listed" is only believed when tasklist works, which it shows by listing itself. If it is
  missing or blocked, look at the program file instead of taking the program for stopped. }
var
  TasklistWorks: Boolean;  { remembered: each look takes a noticeable part of a second }

function IsRunning(const ImageName: String): Boolean;
begin
  Result := IsListed(ImageName);
  if Result then
    TasklistWorks := True
  else
  begin
    if not TasklistWorks then
      TasklistWorks := IsListed('tasklist.exe');
    if not TasklistWorks then
      Result := IsInUse(ImageName);
  end;
end;

{ True when the program has gone, within about Seconds. }
function WaitForExit(const ImageName: String; Seconds: Integer): Boolean;
var
  Waited: Integer;
begin
  Waited := 0;
  while IsRunning(ImageName) and (Waited < Seconds * 2) do
  begin
    Sleep(500);
    Waited := Waited + 1;
  end;
  Result := not IsRunning(ImageName);
end;

procedure ForceKill(const ImageName: String);
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM ' + ImageName, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

{ Stops a running Memory Serves so its files can be replaced or removed. Returns False if it
  is still running. 3.0's tray app is asked to quit the way its Quit menu does (WM_CLOSE to its
  window: the icon goes and the server stops). If it doesn't exit in 15 seconds, or there is no such
  window (2.1.3, a copy started with memoryserves-cli.exe), the process is ended. This is
  best effort for 2.1.3: it has no quit hook, so it is simply ended. }
function StopMemoryServes: Boolean;
var
  Wnd: LongInt;
begin
  if IsRunning(ServerExe) then
  begin
    Wnd := FindWindowW(TrayWindowClass, TrayWindowTitle);
    if Wnd <> 0 then
    begin
      PostMessageW(Wnd, WM_CLOSE, 0, 0);
      if not WaitForExit(ServerExe, 15) then
        ForceKill(ServerExe);
    end
    else
      ForceKill(ServerExe);
  end;
  if IsRunning(CliExe) then
    ForceKill(CliExe);
  Result := WaitForExit(ServerExe, 10) and WaitForExit(CliExe, 10);
end;

var
  Is2xInstall: Boolean;

{ [InstallDelete] entries use this: True only when the folder holds a 2.1.3 (py2exe) install. }
function Legacy2x: Boolean;
begin
  Result := Is2xInstall;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  Is2xInstall := FileExists(ExpandConstant('{app}\python27.dll')) or FileExists(ExpandConstant('{app}\library.zip'));
  if not StopMemoryServes then
    Result := 'Setup could not stop Memory Serves. Quit it from its tray icon, or end memoryserves.exe and memoryserves-cli.exe in Task Manager, and run Setup again.';
end;

{ The uninstall log is shared with 2.1.3 (see the top of this file), so the uninstaller deletes
  2.1.3's settings.cfg. Copy it aside before and put it back after. It is in the %LOCALAPPDATA% of the
  account that installed 2.1.3; only the account running the uninstaller is covered. }
function LegacySettings: String;
begin
  Result := ExpandConstant('{localappdata}\MemoryServes\settings.cfg');
end;

function SettingsBackup: String;
begin
  { Not the temp folder: it must outlive the uninstaller if the restore fails. This folder is never uninstalled. }
  Result := ExpandConstant('{commonappdata}\Memory Serves 3\settings.cfg.2x-backup');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    if not StopMemoryServes then
    begin
      SuppressibleMsgBox('The uninstaller could not stop Memory Serves, so nothing was removed. Quit it from its tray icon, or end memoryserves.exe and memoryserves-cli.exe in Task Manager, and uninstall again.', mbError, MB_OK, IDOK);
      { Nothing has been removed yet. Going on would leave the files in use, drop the uninstall
        entry and still exit with 0; this exits with 1 and keeps the entry for another try. }
      Abort;
    end;
    if FileExists(LegacySettings) then
    begin
      ForceDirectories(ExtractFileDir(SettingsBackup));
      if not CopyFile(LegacySettings, SettingsBackup, False) then
        SuppressibleMsgBox('Setup could not back up ' + LegacySettings + ' before uninstalling, so Memory Serves 2.1.3 may lose its settings.', mbError, MB_OK, IDOK);
    end;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    if FileExists(SettingsBackup) then
    begin
      ForceDirectories(ExtractFileDir(LegacySettings));
      { The backup is deleted only after a good restore. }
      if CopyFile(SettingsBackup, LegacySettings, False) then
        DeleteFile(SettingsBackup)
      else
        SuppressibleMsgBox('Setup could not put back ' + LegacySettings + '. Your saved copy is ' + SettingsBackup + '. Copy it back by hand.', mbError, MB_OK, IDOK);
    end;
  end;
end;
