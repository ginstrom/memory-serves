r"""Mako's compiled template modules are code that gets imported, so they must live where only
the account running the server can write (step 05 hand-off to step 09): never the shared temp
folder, which is ``C:\Windows\Temp`` when the server runs as SYSTEM."""

import tempfile

from memoryserves import __version__, presentation


def test_compiled_templates_go_to_the_per_user_local_app_data(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    folder = presentation.module_directory()
    assert folder == tmp_path / "AppData" / "Local" / "MemoryServes" / f"templates-{__version__}"


def test_compiled_templates_are_never_in_a_shared_temp_folder(monkeypatch, tmp_path):
    shared = tmp_path / "Windows" / "Temp"
    monkeypatch.setattr(tempfile, "tempdir", str(shared))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Users" / "me" / "AppData" / "Local"))
    folder = presentation.module_directory()
    assert folder is not None
    assert shared not in folder.parents


def test_without_local_app_data_templates_are_compiled_in_memory(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert presentation.module_directory() is None


def test_the_template_lookup_uses_that_folder():
    expected = presentation.module_directory()
    assert presentation.lookup().module_directory == (str(expected) if expected else None)
