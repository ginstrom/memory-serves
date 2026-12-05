"""The Windows version resource of the two executables (``packaging/version_info.py``)."""

import importlib.util
from pathlib import Path

import pytest

from memoryserves import __version__

PATH = Path(__file__).resolve().parent.parent / "packaging" / "version_info.py"


@pytest.fixture(scope="module")
def version_info():
    spec = importlib.util.spec_from_file_location("ms_version_info", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_version_tuple_has_four_parts(version_info):
    assert version_info.version_tuple("3.0.0") == (3, 0, 0, 0)
    assert version_info.version_tuple("3.12.45") == (3, 12, 45, 0)


@pytest.mark.parametrize("bad", ["3.0", "3.0.0.1", "v3.0.0", "3.0.x", "", "3.0.0-rc1"])
def test_version_tuple_rejects_anything_but_x_y_z(version_info, bad):
    with pytest.raises(ValueError):
        version_info.version_tuple(bad)


def test_version_info_carries_the_package_version(version_info):
    info = version_info.build("memoryserves.exe", "Memory Serves", __version__)
    text = str(info)
    assert f"filevers=({__version__.replace('.', ', ')}, 0)" in text
    assert f"StringStruct('FileVersion', '{__version__}')" in text
    assert "StringStruct('OriginalFilename', 'memoryserves.exe')" in text
    assert "StringStruct('ProductName', 'Memory Serves')" in text
