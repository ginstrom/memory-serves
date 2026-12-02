# Provenance

Memory Serves 3.x is a port of Memory Serves 2.1.3. The original sources are kept, unmodified, under `legacy/` until the port is finished.

## Source

- Repository: <https://github.com/arktos-ai-lab/felix-cat-original> (branch `master`)
- Commit: `b5238890204bd256856c8ef206b327b79411f1cb`
- Paths copied:
  - `companion-tools/memoryserves/MemoryServes/` to `legacy/MemoryServes/`
  - `companion-tools/memoryservesexporter/` to `legacy/memoryservesexporter/`
- Copied on: 2026-12-02 (commit `[MS-01]` "Import Memory Serves 2.1.3 and Exporter ...", the first commit of this repository)

## License

MIT. Copyright (c) 2008 Ginstrom IT Solutions (Ryan Ginstrom); the text is in `LICENSE`, copied from `MITLicense.txt` in the original sources.

## Left out of the copy

These files were not copied because they are not worth porting:

| File | Reason |
|---|---|
| `build.py`, `main.spec`, `setup.py` | py2exe build tooling, replaced by PyInstaller and Inno Setup |
| `sftp.py` | release upload helper |
| `profile_app.py`, `profile.stats` | profiling scratch files |
| `media/manual/.doctrees` | Sphinx build cache |
| `log.txt` | a runtime log |
| `requirements.txt` | a dump of a whole development machine; the new dependency lists are `requirements.txt` and `requirements-dev.txt` at the repository root |

`legacy/MemoryServes/data/data.db` and `legacy/MemoryServes/testdata.db` are kept because they may serve as 2.x SQLite fixtures. Nothing in `legacy/` is ever modified.

The repository `README.md` and `.hgignore` files at `companion-tools/memoryserves/` were not part of the copied paths.

## Modules that were never in the archive

The 2.x code imports `edist` and `normalizer`, but neither is in the archive. They are reimplemented in `memoryserves.matching` (step 02 of the rescue plan). Tests that import them stay marked `legacy_port` until then.

## Differences from the copy

- `docs/manual/` holds a second copy of `legacy/MemoryServes/docs/` (the Sphinx sources of the 2.1.3 manual), as the starting point for the new manual.
- `tests/legacy/` holds the 2.x tests converted to pytest. Python 2 syntax was converted mechanically, imports of 2.x modules now name the placeholder package `memoryserves_2x` (see `tests/legacy/conftest.py`), and the tests for the pickle API were deleted.
