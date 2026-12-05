# PyInstaller spec: one folder, dist/MemoryServes/, with two executables sharing it:
#   memoryserves.exe      windowed tray app (memoryserves.app:main)
#   memoryserves-cli.exe  console tool (memoryserves.cli:main)
#
# Build the manual first (the bundle ships it as manual\):
#   python -m sphinx -b html docs/manual/source docs/manual/_build/html
#   pyinstaller packaging/memoryserves.spec --noconfirm
#
# Templates and static files are data files at memoryserves\templates and memoryserves\static
# inside the bundle, the same place relative to the package as in a source checkout, so the
# code finds them through Path(__file__) with no frozen-specific paths.
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821  (SPECPATH is provided by PyInstaller)
PACKAGE = ROOT / "src" / "memoryserves"
MANUAL = ROOT / "docs" / "manual" / "_build" / "html"

if not (MANUAL / "index.html").is_file():
    raise SystemExit(
        f"The manual is not built ({MANUAL}). Run: python -m sphinx -b html docs/manual/source docs/manual/_build/html"
    )

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("ms_version_info", ROOT / "packaging" / "version_info.py")
version_info = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(version_info)

version = (PACKAGE / "__init__.py").read_text(encoding="utf-8").split('__version__ = "')[1].split('"')[0]
ICON = str(PACKAGE / "static" / "MemoryServes.ico")

datas = [
    (str(PACKAGE / "templates"), "memoryserves/templates"),
    (str(PACKAGE / "static"), "memoryserves/static"),
    (str(MANUAL), "manual"),
    (str(ROOT / "LICENSE"), "."),
]
# pywin32's tray modules are imported inside a function; win32timezone is needed by pywin32
# date handling, and CherryPy/cheroot import some modules by name at run time.
hiddenimports = ["win32timezone", "win32gui", "win32con", "win32gui_struct"]
excludes = ["tkinter", "pytest", "hypothesis", "sphinx", "PyInstaller"]


def analysis(script):
    return Analysis(  # noqa: F821
        [str(ROOT / "packaging" / script)],
        pathex=[str(ROOT / "src")],
        datas=datas,
        hiddenimports=hiddenimports,
        excludes=excludes,
        noarchive=False,
    )


gui = analysis("gui_entry.py")
cli = analysis("cli_entry.py")

gui_exe = EXE(  # noqa: F821
    PYZ(gui.pure),  # noqa: F821
    gui.scripts,
    [],
    exclude_binaries=True,
    name="memoryserves",
    console=False,
    icon=ICON,
    version=version_info.build("memoryserves.exe", "Memory Serves (tray app)", version),
)
cli_exe = EXE(  # noqa: F821
    PYZ(cli.pure),  # noqa: F821
    cli.scripts,
    [],
    exclude_binaries=True,
    name="memoryserves-cli",
    console=True,
    icon=ICON,
    version=version_info.build("memoryserves-cli.exe", "Memory Serves (command line)", version),
)

COLLECT(  # noqa: F821
    gui_exe, gui.binaries, gui.datas,
    cli_exe, cli.binaries, cli.datas,
    name="MemoryServes",
)
