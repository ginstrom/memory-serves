# Provenance

Memory Serves 3.x is a port of Memory Serves 2.1.3. The original sources were kept, unmodified, under `legacy/` while the port was written. Step 09 of the rescue plan removed that folder; the sources are at the commit below.

## Source

- Repository: <https://github.com/arktos-ai-lab/felix-cat-original> (branch `master`)
- Commit: `b5238890204bd256856c8ef206b327b79411f1cb`
- Paths copied:
  - `companion-tools/memoryserves/MemoryServes/` to `legacy/MemoryServes/`
  - `companion-tools/memoryservesexporter/` to `legacy/memoryservesexporter/`
- Copied on: 2026-12-02 (commit `[MS-01]` "Import Memory Serves 2.1.3 and Exporter ...", the first commit of this repository)
- Removed on: 2026-12-05 (step 09, `[MS-09]`). This repository's history still holds the copy (`git show 26d16f8:legacy/MemoryServes/...`), and the upstream commit above holds the originals.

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

`legacy/MemoryServes/data/data.db` and `legacy/MemoryServes/testdata.db` were kept because they serve as the basis of the 2.x SQLite fixtures (`fixtures/legacy/`). Nothing in `legacy/` was ever modified; the folder is gone (see "Removed on" above) and its last state is in commit `26d16f8` and its descendants up to step 09.

The repository `README.md` and `.hgignore` files at `companion-tools/memoryserves/` were not part of the copied paths.

## Modules that were never in the archive

The 2.x code imports `edist` and `normalizer`, but neither is in the archive. They are reimplemented in `memoryserves.matching` (step 02 of the rescue plan). Tests that import them stay marked `legacy_port` until then.

## Differences from the copy

- `docs/manual/` started as a copy of `legacy/MemoryServes/docs/` (the Sphinx sources of the 2.1.3 manual; the original is in commit `26d16f8`), and is now the 3.x manual.
- `tests/legacy/` holds the 2.x tests converted to pytest. Python 2 syntax was converted mechanically, imports of 2.x modules now name the placeholder package `memoryserves_2x` (see `tests/legacy/conftest.py`), and the tests for the pickle API were deleted.

## Vendored third-party files (step 05)

Downloaded 2026-12-04, with the maintainer's OK, from code.jquery.com only. jQuery and jQuery UI are MIT licensed (OpenJS Foundation and other contributors; <https://jquery.org/license>). The version banners in the files were checked. The SHA-256 (base64) of the two `.js` files equals the SRI hash code.jquery.com publishes on its `/jquery/` and `/ui/` pages. It publishes none for the theme CSS or images, so those hashes are as downloaded. The files are served at `/media/...` from `src/memoryserves/static/`.

| File under `src/memoryserves/static/` | Source URL | SHA-256 (hex) |
|---|---|---|
| `js/jquery-3.7.1.min.js` | <https://code.jquery.com/jquery-3.7.1.min.js> | `fc9a93dd241f6b045cbff0481cf4e1901becd0e12fb45166a8f17f95823f0b1a` |
| `js/jquery-ui-1.13.3.min.js` | <https://code.jquery.com/ui/1.13.3/jquery-ui.min.js> | `b30d2234d5e63896d085816e0bd385da43a50f929029ed72e657c19f80bd4a38` |
| `css/jquery-ui-1.13.3.min.css` | <https://code.jquery.com/ui/1.13.3/themes/base/jquery-ui.min.css> | `5e2a8c299afa299746a26440969111454ea30b2f2eab052ccbe43efffcbc077f` |
| `css/images/ui-icons_444444_256x240.png` | <https://code.jquery.com/ui/1.13.3/themes/base/images/ui-icons_444444_256x240.png> | `bd0cd718fd018bf306c3327063eb10a7a929c0df9ac1b387192a574370c65625` |
| `css/images/ui-icons_555555_256x240.png` | same folder, same name | `7dfffbbe96d18869a4fd6266164671a7aa9e8396614b6008db01fcf71671fe02` |
| `css/images/ui-icons_777620_256x240.png` | same folder, same name | `8f8775b19cabddeebc3d14d34cfe796bd30d7ccfbc8b3ddda4d920efba75e7f8` |
| `css/images/ui-icons_777777_256x240.png` | same folder, same name | `3eb52a825d71a218153461e907580cc650a165aec2fc36e25bce5b177d5e77fb` |
| `css/images/ui-icons_cc0000_256x240.png` | same folder, same name | `8f98c3119565b3d2fabc79d090fe279fd73df290b18f347ff4afbab4f637216c` |
| `css/images/ui-icons_ffffff_256x240.png` | same folder, same name | `288abba3b3c02948d4b2317486b73ba46339ed4bd331a5ca40a4635477e7a32e` |
