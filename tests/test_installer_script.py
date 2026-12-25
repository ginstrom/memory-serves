"""Static checks of ``packaging/MemoryServes.iss`` (design 5.7, 6.1): the upgrade-safety review.

The real installs (clean, and over 2.1.3) are run on the test VM in step 13; these tests only read
the script. Compiling it is done by the release workflow and by hand (see the step 09 record).
"""

import re
from pathlib import Path

import pytest

from memoryserves import app, tray

ISS = (Path(__file__).resolve().parent.parent / "packaging" / "MemoryServes.iss").read_text(encoding="utf-8")


def sections() -> dict[str, list[str]]:
    """Section name -> its non-blank, non-comment lines."""
    found: dict[str, list[str]] = {}
    current = None
    for line in ISS.splitlines():
        stripped = line.strip()
        if match := re.fullmatch(r"\[(\w+)\]", stripped):
            current = found.setdefault(match.group(1), [])
        elif current is not None and stripped and not stripped.startswith(";"):
            current.append(stripped)
    return found


def setup_value(name: str) -> str:
    return next(line.split("=", 1)[1] for line in sections()["Setup"] if line.startswith(name + "="))


def test_the_app_id_is_the_one_2_1_3_used_implicitly():
    # 2.1.3's script had no AppId, so Inno used its AppName: "Memory Serves".
    assert setup_value("AppId") == "Memory Serves"
    assert setup_value("AppName") == "Memory Serves"


def test_the_installer_refuses_to_build_without_a_version():
    assert re.search(r"#ifndef AppVersion\s+#error", ISS)
    assert setup_value("AppVersion") == "{#AppVersion}"
    assert setup_value("OutputBaseFilename") == "MemoryServes-Setup-{#AppVersion}"
    assert setup_value("OutputDir") == "Output"


def test_it_installs_into_program_files_with_admin_rights():
    assert setup_value("DefaultDirName") == r"{autopf}\MemoryServes"
    assert setup_value("PrivilegesRequired") == "admin"


def test_it_stays_32_bit_mode_so_the_2_1_3_entry_is_found():
    setup = " ".join(sections()["Setup"])  # comments explain it, so look at real settings only
    assert "ArchitecturesInstallIn64BitMode" not in setup
    assert "ArchitecturesAllowed" not in setup


# Every file 2.1.3 (py2exe) put in its program folder, read from the step 13 VM inventory of a real
# 2.1.3 install (evidence/inventory.txt, label a2-before-upgrade), minus unins000.* (shared with 3.0).
LEGACY_PROGRAM_FILES = """
API-MS-Win-Core-LocalRegistry-L1-1-0.dll ClearUsers.exe MemoryImporter.exe MemoryServes.exe.log
MITLicense.txt MITLicenseJ.txt MPR.dll MSVCP90.dll MSVCR90.DLL gdiplus.dll library.zip
python27.dll pywintypes27.dll sqlite3.dll w9xpopen.exe
wxbase30u_net_vc90.dll wxbase30u_vc90.dll wxmsw30u_adv_vc90.dll wxmsw30u_core_vc90.dll
wxmsw30u_html_vc90.dll
_ctypes.pyd _hashlib.pyd _socket.pyd _sqlite3.pyd _ssl.pyd _win32sysloader.pyd bz2.pyd edist.pyd
lxml.etree.pyd lxml.objectify.pyd markupsafe._speedups.pyd normalizer.pyd perfmon.pyd pyexpat.pyd
select.pyd servicemanager.pyd simplejson._speedups.pyd sqlalchemy.cprocessors.pyd
sqlalchemy.cresultproxy.pyd unicodedata.pyd win32api.pyd win32event.pyd win32evtlog.pyd
win32gui.pyd win32pipe.pyd win32service.pyd win32wnet.pyd
wx._controls_.pyd wx._core_.pyd wx._gdi_.pyd wx._misc_.pyd wx._windows_.pyd
""".split()  # noqa: SIM905  (a list of 60 names, one per word, is harder to compare with the inventory)


def install_delete_names() -> list[str]:
    return [re.search(r'Name: "([^"]+)"', entry).group(1) for entry in sections()["InstallDelete"]]


def test_install_delete_removes_only_2_1_3_files_under_the_app_and_start_menu_folders():
    names = install_delete_names()
    assert all(name.startswith(("{app}\\", "{group}\\")) for name in names)
    assert not any("appdata" in name.lower() for name in names)
    assert not any("unins000" in name.lower() for name in names)  # the uninstaller is shared


def test_install_delete_removes_every_2_1_3_program_file_by_name():
    names = {name.lower() for name in install_delete_names()}
    missing = [file for file in LEGACY_PROGRAM_FILES if rf"{{app}}\{file}".lower() not in names]
    assert missing == []
    assert {r"{app}\media", r"{app}\templates"} <= names  # 2.1.3's web files, replaced by the bundle


def test_install_delete_has_no_wildcards_that_could_catch_3_0_files_or_user_files():
    assert not [name for name in install_delete_names() if "*" in name or "?" in name]


def test_install_delete_never_names_a_file_the_3_0_bundle_puts_in_the_app_folder():
    # PyInstaller one-folder bundle: only the two executables sit in {app}; the rest is _internal.
    ours = {"memoryserves.exe", "memoryserves-cli.exe", "_internal"}
    names = {name.rsplit("\\", 1)[1].lower() for name in install_delete_names() if name.startswith("{app}")}
    assert not names & ours
    assert "memoryserves.exe" not in {file.lower() for file in LEGACY_PROGRAM_FILES}


def test_nothing_deletes_the_data_folder_on_uninstall():
    assert "UninstallDelete" not in sections()
    data_dirs = [line for line in sections()["Dirs"] if "{commonappdata}" in line]
    assert len(data_dirs) == 3  # Memory Serves 3, data, logs
    assert all("uninsneveruninstall" in line for line in data_dirs)
    assert not any("commonappdata" in line and "Type: files" in line for line in sections()["InstallDelete"])


def test_data_and_log_folders_are_writable_by_the_signed_in_user():
    dirs = {line.split('"')[1]: line for line in sections()["Dirs"]}
    for name in (r"{commonappdata}\Memory Serves 3\data", r"{commonappdata}\Memory Serves 3\logs"):
        assert "Permissions: users-modify" in dirs[name]


@pytest.mark.parametrize("task", ["startup", "firewall"])
def test_the_tasks_are_checked_by_default(task):
    line = next(entry for entry in sections()["Tasks"] if entry.startswith(f'Name: "{task}"'))
    assert "unchecked" not in line


def test_the_startup_shortcut_starts_the_tray_app_quietly_for_the_task():
    line = next(entry for entry in sections()["Icons"] if entry.startswith('Name: "{commonstartup}'))
    assert r'Filename: "{app}\memoryserves.exe"' in line
    assert "--no-browser" in line
    assert "Tasks: startup" in line


def test_the_firewall_rule_matches_the_default_port_and_is_removed_on_uninstall():
    assert f'#define AppPort "{app.DEFAULT_PORT}"' in ISS
    run = [line for line in sections()["Run"] if "netsh.exe" in line]
    add = next(line for line in run if "add rule" in line)
    assert 'name=""{#FirewallRule}""' in add
    assert "dir=in action=allow protocol=TCP localport={#AppPort} profile=private" in add
    assert "Tasks: firewall" in add and "runhidden" in add
    assert '#define FirewallRule "Memory Serves"' in ISS
    (remove,) = sections()["UninstallRun"]
    assert "delete rule" in remove and 'name=""{#FirewallRule}""' in remove
    assert 'RunOnceId: "' in remove and "runhidden" in remove


def test_the_bundle_is_taken_from_dist_and_the_program_can_be_launched_after_install():
    (files,) = sections()["Files"]
    assert r'Source: "..\dist\MemoryServes\*"' in files and "recursesubdirs" in files
    launch = next(line for line in sections()["Run"] if "postinstall" in line)
    assert "memoryserves.exe" in launch and "skipifsilent" in launch


# ------------------------------------------------------------------------------ [Code]


def code() -> str:
    return ISS[ISS.index("[Code]"):] if "[Code]" in ISS else ""


def test_running_programs_are_stopped_before_files_are_replaced_and_before_uninstalling():
    # Restart Manager can't close the hidden-window tray app (step 13, F-C), so the script does it.
    assert setup_value("CloseApplications") == "no"
    text = code()
    assert "function PrepareToInstall(" in text
    uninstall_step = text.split("procedure CurUninstallStepChanged(")[1]
    assert "StopMemoryServes" in uninstall_step.split("usPostUninstall")[0]  # after the user confirmed
    assert text.count("StopMemoryServes") >= 3  # the function, PrepareToInstall, the uninstall step


def test_the_clean_quit_is_wm_close_to_the_tray_window_the_app_creates():
    text = code()
    assert f"'{tray.WINDOW_CLASS}'" in text and f"'{tray.WINDOW_TITLE}'" in text
    assert "FindWindowW@user32.dll" in text and "PostMessageW@user32.dll" in text
    assert "WM_CLOSE = $0010" in text


def test_a_program_that_does_not_quit_is_force_killed_and_a_survivor_stops_the_install():
    text = code()
    assert "taskkill.exe" in text and "/F" in text
    assert "memoryserves.exe" in text.lower() and "memoryserves-cli.exe" in text.lower()
    assert "tasklist" in text.lower()
    assert "Result :=" in text.split("function PrepareToInstall(")[1].split("end;")[0]


def test_a_survivor_stops_the_uninstall_before_anything_is_removed():
    # memory-serves #1. tests/test_uninstaller_run.py runs this for real where Inno Setup is installed.
    step = code().split("procedure CurUninstallStepChanged(")[1]
    failed = step.split("if not StopMemoryServes then")[1].split("if FileExists(LegacySettings)")[0]
    assert "SuppressibleMsgBox(" in failed and "Abort;" in failed


def test_both_could_not_stop_messages_name_both_programs():
    messages = [line for line in code().splitlines() if "could not stop Memory Serves" in line]
    assert len(messages) == 2
    assert all("memoryserves.exe" in line and "memoryserves-cli.exe" in line for line in messages)


def test_windows_tools_are_named_by_full_path():
    # With NoDefaultCurrentDirectoryInExePath set, Git's or Cygwin's find.exe earlier on PATH made
    # every program look stopped.
    is_listed = code().split("function IsListed(")[1].split("\nend;")[0]
    commands = re.sub(r"\{ .*?\}", "", is_listed, flags=re.DOTALL)  # without the comments
    for tool in ("cmd.exe", "tasklist.exe", "find.exe"):
        assert commands.count(tool) == commands.count("{sys}\\" + tool) == 1


def test_uninstalling_3_0_leaves_2_1_3s_settings_cfg_alone():
    # The merged uninstall log lists 2.1.3's files, settings.cfg among them (step 13, F3).
    text = code()
    assert "procedure CurUninstallStepChanged(" in text
    before = text.split("usUninstall")[1]
    assert "settings.cfg" in text and "{localappdata}" in text
    assert "usPostUninstall" in text
    assert text.index("usUninstall") < text.index("usPostUninstall")
    assert "CopyFile(" in before


def test_the_firewall_task_says_private_networks_only():
    task = next(entry for entry in sections()["Tasks"] if entry.startswith('Name: "firewall"'))
    assert "Private networks only" in task
    assert "Public network" in task and "ask" in task


def test_the_manual_says_the_firewall_rule_is_private_only_and_what_to_do_on_a_public_network():
    manual = (Path(__file__).resolve().parent.parent / "docs" / "manual" / "source" / "installing.rst").read_text(
        encoding="utf-8")
    assert "**Private networks only**" in manual
    assert "Public nor Domain" in manual and "set the network to Private" in manual
    assert "every** running copy" in manual and "licence files" in manual and "for the Windows account that runs the uninstaller" in manual
    assert "Windows Firewall prompt" in manual


def test_every_install_delete_entry_runs_only_over_a_2_x_install():
    # A fresh install into a folder that happens to have its own media\ or templates\ must not
    # delete them: the entries run only when python27.dll or library.zip was there.
    entries = sections()["InstallDelete"]
    assert entries and all("Check: Legacy2x" in entry for entry in entries)
    text = code()
    assert "function Legacy2x: Boolean" in text
    detect = text.split("function PrepareToInstall(")[1].split("\nend;")[0]
    assert "python27.dll" in detect and "library.zip" in detect and "Is2xInstall :=" in detect


def test_the_settings_backup_survives_the_uninstaller_and_is_removed_only_after_a_good_restore():
    text = code()
    step = text.split("procedure CurUninstallStepChanged(")[1]
    backup = text.split("function SettingsBackup: String;")[1].split("end;")[0]
    assert r"{commonappdata}\Memory Serves 3\settings.cfg.2x-backup" in backup  # not {tmp}
    save, restore = step.split("usPostUninstall")
    assert "CopyFile(LegacySettings, SettingsBackup" in save
    assert "CopyFile(SettingsBackup, LegacySettings" in restore
    # both copies are checked, the backup is deleted only inside the success branch, and a failure
    # names the backup file
    assert "if not CopyFile(LegacySettings, SettingsBackup" in save
    assert "if CopyFile(SettingsBackup, LegacySettings" in restore
    success, failure = restore.split("else", 1)
    assert "DeleteFile(SettingsBackup)" in success and "DeleteFile" not in failure
    assert "SuppressibleMsgBox" in failure and "SettingsBackup" in failure
    assert text.index("CopyFile(LegacySettings") < text.index("CopyFile(SettingsBackup")


def test_3_0_creates_nothing_in_the_2_x_folders():
    r"""2.1.3 uses %ProgramData%\MemoryServes whenever that folder exists, so 3.0 must not create it:
    after uninstalling 3.0, a reinstalled 2.1.3 would ignore its data in %LOCALAPPDATA%\MemoryServes
    (review finding 3). 3.0's folders are "Memory Serves 3"; the only 2.x path the script names is
    2.1.3's settings.cfg, which it backs up and restores."""
    dirs = [line.split('"')[1] for line in sections()["Dirs"]]
    assert dirs == [r"{commonappdata}\Memory Serves 3", r"{commonappdata}\Memory Serves 3\data",
                    r"{commonappdata}\Memory Serves 3\logs"]  # fmt: skip
    script = "".join(line + "\n" for line in ISS.splitlines() if not line.strip().startswith(";"))
    assert r"{commonappdata}\MemoryServes" not in script
    assert re.findall(r"\{localappdata\}\\MemoryServes[^'\"]*", script) == [r"{localappdata}\MemoryServes\settings.cfg"]


def test_the_folder_names_match_the_program():
    assert app.default_data_folder().parent.name == app.APP_FOLDER == "Memory Serves 3"
    for sub in ("data", "logs"):
        assert "{commonappdata}" + "\\" + app.APP_FOLDER + "\\" + sub in ISS
