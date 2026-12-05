"""The Windows version resource (Details tab) of the PyInstaller executables.

``memoryserves.spec`` calls ``build(...)`` with ``memoryserves.__version__`` so the files and
the installer agree. Needs PyInstaller only to build the resource, not to read the version.
"""

import re

COMPANY = "Ginstrom IT Solutions (GITS)"
COPYRIGHT = "Copyright (c) 2008 Ginstrom IT Solutions (GITS). MIT License."


def version_tuple(version: str) -> tuple[int, int, int, int]:
    """``"3.0.0"`` -> ``(3, 0, 0, 0)``. Only ``X.Y.Z`` is accepted, as in the release workflow."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"Version must look like 1.2.3, got {version!r}.")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch, 0


def build(original_filename: str, description: str, version: str):
    """A PyInstaller ``VSVersionInfo`` for one executable."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    numbers = version_tuple(version)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0x0, OS=0x40004,
                          fileType=0x1, subtype=0x0, date=(0, 0)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", COMPANY),
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", version),
                StringStruct("InternalName", original_filename.removesuffix(".exe")),
                StringStruct("LegalCopyright", COPYRIGHT),
                StringStruct("OriginalFilename", original_filename),
                StringStruct("ProductName", "Memory Serves"),
                StringStruct("ProductVersion", version),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
