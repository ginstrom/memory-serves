"""``tools/make-release-files.ps1``: SHA256SUMS.txt in the C9 format (step 09).

Runs the script under Windows PowerShell 5.1 (and PowerShell 7 where installed) in a temporary
output folder, with a dummy installer file.
"""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "make-release-files.ps1"
SHELLS = [name for name in ("powershell", "pwsh") if shutil.which(name)]

pytestmark = pytest.mark.skipif(not SHELLS, reason="PowerShell is not installed")


def run(shell: str, *args: str):
    return subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
        check=False, capture_output=True, text=True, timeout=120,
    )


@pytest.fixture
def out_dir(tmp_path):
    folder = tmp_path / "Output"
    folder.mkdir()
    return folder


@pytest.mark.parametrize("shell", SHELLS)
def test_writes_one_line_in_the_c9_format(shell, out_dir):
    installer = out_dir / "MemoryServes-Setup-3.0.0.exe"
    installer.write_bytes(b"MZ not really an installer \x00\xff" * 100)
    result = run(shell, "-Version", "3.0.0", "-OutDir", str(out_dir))
    assert result.returncode == 0, result.stderr
    data = (out_dir / "SHA256SUMS.txt").read_bytes()
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    assert data == f"{digest}  MemoryServes-Setup-3.0.0.exe\n".encode("ascii")  # LF, no BOM, two spaces
    assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("shell", SHELLS)
def test_works_when_get_filehash_is_unavailable(shell, out_dir):
    # On GitHub's Windows runners, Windows PowerShell started from a PowerShell 7 step inherits
    # PowerShell 7's module path and can't load Get-FileHash. The script must not depend on it.
    installer = out_dir / "MemoryServes-Setup-3.1.4.exe"
    installer.write_bytes(b"abc")
    command = ("function global:Get-FileHash { throw 'Get-FileHash is unavailable' }; "
               f"& '{SCRIPT}' -Version 3.1.4 -OutDir '{out_dir}'; exit $LASTEXITCODE")
    result = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                            check=False, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr + result.stdout
    expected = hashlib.sha256(b"abc").hexdigest()
    assert (out_dir / "SHA256SUMS.txt").read_text(encoding="ascii").split()[0] == expected


@pytest.mark.parametrize("shell", SHELLS)
def test_a_missing_installer_is_an_error_and_writes_nothing(shell, out_dir):
    result = run(shell, "-Version", "3.0.0", "-OutDir", str(out_dir))
    assert result.returncode != 0
    assert "Installer not found" in result.stderr + result.stdout
    assert not (out_dir / "SHA256SUMS.txt").exists()


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("version", ["3.0", "v3.0.0", "3.0.0-rc1", "3.0.0.1", "x"])
def test_a_bad_version_is_an_error(shell, out_dir, version):
    (out_dir / f"MemoryServes-Setup-{version}.exe").write_bytes(b"x")
    result = run(shell, "-Version", version, "-OutDir", str(out_dir))
    assert result.returncode != 0
    assert "Version must look like 1.2.3" in result.stderr + result.stdout
    assert not (out_dir / "SHA256SUMS.txt").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_a_stale_sums_file_is_replaced(shell, out_dir):
    (out_dir / "MemoryServes-Setup-3.0.0.exe").write_bytes(b"new")
    (out_dir / "SHA256SUMS.txt").write_text("old\n" * 5)
    assert run(shell, "-Version", "3.0.0", "-OutDir", str(out_dir)).returncode == 0
    assert len((out_dir / "SHA256SUMS.txt").read_text().splitlines()) == 1
