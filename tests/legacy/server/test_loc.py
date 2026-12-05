r"""2.x ``loc`` tests, ported to the C9 locations in memoryserves.app (step 05).

2.x found its folders next to the module or the frozen exe and copied resources into
``%LOCALAPPDATA%``. 3.x keeps templates and static files inside the package and data in
``%ProgramData%\Memory Serves 3\data`` (C9, amended by review finding 3), so these tests now check ``app.default_data_folder``,
``log_folder_for``, ``resolve_data_folder`` and the package folders. Deleted, with nothing left to
test: ``module_path`` and ``we_are_frozen`` (TestGetModulePath, the frozen variants of TestGetDir),
``get_local_app_data_folder``/``get_ms_dir`` (TestGetFakedDirs) and ``ensure_res_dir``
(TestEnsureResDir); packaging is step 09's.
"""

from pathlib import Path

from memoryserves import app, presentation
from memoryserves.store import Store
from memoryserves.web import STATIC_DIR


class TestGetDir:
    def test_media(self):
        assert STATIC_DIR.is_dir()
        assert (STATIC_DIR / "style.css").is_file()
        assert (STATIC_DIR / "MemoryServes.ico").is_file()

    def test_template(self):
        assert presentation.TEMPLATE_DIR.is_dir()
        assert (presentation.TEMPLATE_DIR / "base.html").is_file()

    def test_data(self, monkeypatch):
        monkeypatch.setenv("ProgramData", r"C:\common")
        assert app.default_data_folder() == Path(r"C:\common\Memory Serves 3\data")

    def test_log(self):
        assert app.log_folder_for(Path(r"C:\common\Memory Serves 3\data")) == Path(r"C:\common\Memory Serves 3\logs")

    def test_compiled_templates_are_not_in_the_install_folder(self):
        # Where they do go (per-user local app data) is tested in tests/test_template_cache.py.
        folder = presentation.module_directory()
        assert folder is None or "Memory Serves 3" in str(folder)
        assert folder is None or not str(folder).startswith(str(presentation.TEMPLATE_DIR))


class TestResolveDataFolder:
    def test_command_line_wins(self, tmp_path):
        assert app.resolve_data_folder(str(tmp_path / "x"), default=tmp_path) == tmp_path / "x"

    def test_default(self, tmp_path):
        assert app.resolve_data_folder(None, default=tmp_path) == tmp_path

    def test_setting_redirects_once(self, tmp_path):
        other = tmp_path / "other"
        other.mkdir()
        store = Store.open(tmp_path / app.STORE_NAME)
        store.set_setting("data_folder", str(other))
        store.close()
        assert app.resolve_data_folder(None, default=tmp_path) == other

    def test_setting_to_missing_folder_is_ignored(self, tmp_path):
        store = Store.open(tmp_path / app.STORE_NAME)
        store.set_setting("data_folder", str(tmp_path / "missing"))
        store.close()
        assert app.resolve_data_folder(None, default=tmp_path) == tmp_path
