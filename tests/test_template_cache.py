r"""Mako's compiled template modules are code that gets imported, so they must live where only
the account running the server can write (step 05 hand-off to step 09): never the shared temp
folder, which is ``C:\Windows\Temp`` when the server runs as SYSTEM."""

import tempfile

from memoryserves import __version__, presentation


def test_compiled_templates_go_to_the_per_user_local_app_data(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    folder = presentation.module_directory()
    # Not %LOCALAPPDATA%\MemoryServes: that is 2.x's folder, and 3.0 creates none of 2.x's folders.
    assert folder == tmp_path / "AppData" / "Local" / "Memory Serves 3" / f"templates-{__version__}"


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


def test_an_unwritable_module_folder_falls_back_to_memory_with_a_warning(monkeypatch, tmp_path, caplog):
    blocker = tmp_path / "Local"
    blocker.write_text("a file where the folder should go")  # makedirs fails under it
    monkeypatch.setenv("LOCALAPPDATA", str(blocker))
    with caplog.at_level("WARNING", logger="memoryserves.presentation"):
        assert presentation.usable_module_directory() is None
    assert any("compiled in memory" in record.getMessage() for record in caplog.records)


def test_a_writable_module_folder_is_used_and_left_clean(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    folder = presentation.usable_module_directory()
    assert folder == presentation.module_directory()
    assert folder.is_dir() and list(folder.iterdir()) == []  # the write probe is removed


def test_the_lookup_is_built_from_the_usable_folder():
    expected = presentation.usable_module_directory()
    assert presentation.lookup().module_directory == (str(expected) if expected else None)
