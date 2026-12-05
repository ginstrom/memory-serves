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
; - [InstallDelete] removes 2.1.3's py2exe files from {app}. Nothing else is deleted.
; - Data and logs live in {commonappdata}\MemoryServes. This script never deletes them, on
;   upgrade or uninstall, and never touches 2.x's data.pk / data.db / prefs, wherever they are.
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
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; Both are on by default (no "unchecked" flag).
Name: "startup"; Description: "Start Memory Serves when I sign in to Windows"; GroupDescription: "Options:"
Name: "firewall"; Description: "Allow Felix on other computers to connect (add a Windows Firewall rule for TCP port {#AppPort}, private networks)"; GroupDescription: "Options:"

[Dirs]
; The server runs as the signed-in user, who must be able to write the store and the log.
; uninsneveruninstall: the uninstaller leaves these folders and everything in them.
Name: "{commonappdata}\MemoryServes"; Flags: uninsneveruninstall
Name: "{commonappdata}\MemoryServes\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\MemoryServes\logs"; Permissions: users-modify; Flags: uninsneveruninstall

[InstallDelete]
; 2.1.3 (py2exe) leftovers, only under {app}.
Type: files; Name: "{app}\library.zip"
Type: files; Name: "{app}\*.pyd"
Type: files; Name: "{app}\python27.dll"
Type: files; Name: "{app}\w9xpopen.exe"
; 2.1.3's other programs (replaced by "memoryserves-cli reset-admin", "import-legacy" and "export")
; and its copies of the web files (3.0 serves them from inside the program folder).
Type: files; Name: "{app}\ClearUsers.exe"
Type: files; Name: "{app}\MemoryImporter.exe"
Type: filesandordirs; Name: "{app}\media"
Type: filesandordirs; Name: "{app}\templates"
Type: files; Name: "{group}\Clear Users.lnk"
Type: files; Name: "{group}\Memory Importer.lnk"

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
