"""Static checks of ``packaging/MemoryServes.iss`` (design 5.7, 6.1): the upgrade-safety review.

The real installs (clean, and over 2.1.3) are run on the test VM in step 13; these tests only read
the script. Compiling it is done by the release workflow and by hand (see the step 09 record).
"""

import re
from pathlib import Path

import pytest

from memoryserves import app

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


def test_install_delete_removes_only_2_1_3_files_under_the_app_and_start_menu_folders():
    entries = sections()["InstallDelete"]
    names = [re.search(r'Name: "([^"]+)"', entry).group(1) for entry in entries]
    for required in ("library.zip", "*.pyd", "python27.dll", "w9xpopen.exe"):
        assert rf"{{app}}\{required}" in names
    assert all(name.startswith(("{app}\\", "{group}\\")) for name in names)
    assert not any("appdata" in name.lower() for name in names)


def test_nothing_deletes_the_data_folder_on_uninstall():
    assert "UninstallDelete" not in sections()
    data_dirs = [line for line in sections()["Dirs"] if "{commonappdata}" in line]
    assert len(data_dirs) == 3  # MemoryServes, data, logs
    assert all("uninsneveruninstall" in line for line in data_dirs)
    assert not any("commonappdata" in line and "Type: files" in line for line in sections()["InstallDelete"])


def test_data_and_log_folders_are_writable_by_the_signed_in_user():
    dirs = {line.split('"')[1]: line for line in sections()["Dirs"]}
    for name in (r"{commonappdata}\MemoryServes\data", r"{commonappdata}\MemoryServes\logs"):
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
