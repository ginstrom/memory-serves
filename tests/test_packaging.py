"""The built wheel carries the templates and static files (step 05 added package-data for
them but never built a wheel). Builds a wheel from a copy of the sources, offline, with the
installed setuptools. The PyInstaller bundle is checked separately (see the step 09 record)."""

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def wheel_names(tmp_path_factory) -> set[str]:
    work = tmp_path_factory.mktemp("wheel")
    src = work / "src"
    src.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy(ROOT / name, src / name)
    shutil.copytree(ROOT / "src", src / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    out = work / "out"
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "--no-build-isolation", "-w", str(out), "-q"],
        cwd=src, check=True, capture_output=True, text=True, timeout=300,
    )
    (wheel,) = out.glob("memoryserves-*.whl")
    return set(zipfile.ZipFile(wheel).namelist())


@pytest.mark.parametrize("name", [
    "memoryserves/templates/base.html",
    "memoryserves/templates/help.html",
    "memoryserves/static/style.css",
    "memoryserves/static/memoryserves.js",
    "memoryserves/static/copytext.js",
    "memoryserves/static/MemoryServes.ico",
    "memoryserves/static/favicon.ico",
    "memoryserves/static/js/jquery-3.7.1.min.js",
    "memoryserves/static/js/jquery-ui-1.13.3.min.js",
    "memoryserves/static/css/jquery-ui-1.13.3.min.css",
    "memoryserves/static/css/images/ui-icons_444444_256x240.png",
])
def test_wheel_contains(wheel_names, name):
    assert name in wheel_names


def test_wheel_has_every_template_and_static_file(wheel_names):
    package = ROOT / "src" / "memoryserves"
    for folder in ("templates", "static"):
        for path in (package / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                assert f"memoryserves/{folder}/{path.relative_to(package / folder).as_posix()}" in wheel_names
