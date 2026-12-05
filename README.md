# Memory Serves

Memory Serves is a shared translation memory server for [Felix CAT](https://github.com/ginstrom/felix). It stores translation memories and glossaries on one machine and serves them to Felix clients over HTTP, with a web interface for managing memories, records and users. This repository is the Python 3 rescue of Memory Serves 2.1.3 (version 3.0.0 and later); see `PROVENANCE.md` for where the code came from.

## Installing

Download `MemoryServes-Setup-<version>.exe` and `SHA256SUMS.txt` from the repository's Releases page and run the installer (it needs administrator rights).

- **SmartScreen.** The installer is not code-signed, so Windows SmartScreen may warn about it. Check the file first: `Get-FileHash .\MemoryServes-Setup-<version>.exe` must print the hash on the matching line of `SHA256SUMS.txt`. Then choose **More info**, **Run anyway**.
- **Options**, both on by default: start Memory Serves when you sign in to Windows (a quiet start with the tray icon, no browser), and a Windows Firewall rule that lets Felix on other computers connect (inbound TCP 8765, Private networks only, not Public or Domain: set the network to Private, or allow the Windows Firewall prompt). If you run the server on another port, add your own rule; the manual shows how.
- **Data.** Memories, users and settings are in `%ProgramData%\Memory Serves 3\data\memoryserves.db`; the log is `%ProgramData%\Memory Serves 3\logs\memoryserves.log`. The uninstaller never deletes them. Every local account can read and change these files, so run the server on a computer whose accounts you trust. (The folder is not 2.x's `MemoryServes`, which 3.0 never creates.)
- **Upgrading from 2.1.3.** Run the installer over it. 2.1.3's program files are replaced; its data is not touched. On first start Memory Serves 3 imports the 2.x data (`data.pk` or `data.db`, from `%ProgramData%\MemoryServes\data` or `%LOCALAPPDATA%\MemoryServes\data`), and the home page says what was imported. The 2.x files are not changed.
- **Rolling back.** Uninstall Memory Serves 3 and reinstall 2.1.3, which finds its own data as it was (copy `%LOCALAPPDATA%\MemoryServes\settings.cfg` aside first: reinstalling 2.1.3 resets it). Edits made while 3.0 was running are not in it, so export anything you want to keep first (`memoryserves-cli export`, or the download links in the web interface).

The manual ships with the program (Start menu, **Memory Serves Manual**). Its source is in `docs/manual/`.

## Building a release

From a development environment as below, and with [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed:

```
.venv\Scripts\python -m sphinx -b html docs/manual/source docs/manual/_build/html
.venv\Scripts\pyinstaller packaging/memoryserves.spec --noconfirm
iscc /DAppVersion=<version> packaging\MemoryServes.iss
powershell -File tools\make-release-files.ps1 -Version <version>
```

`<version>` is `__version__` in `src/memoryserves/__init__.py`. This produces `dist\MemoryServes\` (the bundle: `memoryserves.exe`, `memoryserves-cli.exe`), `packaging\Output\MemoryServes-Setup-<version>.exe` and `packaging\Output\SHA256SUMS.txt`. Pushing a tag `v<version>` runs `.github/workflows/release.yml`, which does the same and attaches both files to a draft GitHub release (unsigned). Running that workflow by hand is a dry run: no attestation and no release.

## Development

Python 3.12 or later on Windows is required.

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check
```

The 2.x tests that were converted to pytest live in `tests/legacy/`; those still marked `legacy_port` are skipped ("2.x test awaiting port"). The original 2.x sources are no longer in this repository; `PROVENANCE.md` names the commit they came from.

The tests also need Node.js for one JavaScript test (skipped if it is missing) and Windows PowerShell for the release-file tests.

The `requirements.in` and `requirements-dev.in` files list the direct dependencies. To refresh the hash-pinned `requirements.txt` and `requirements-dev.txt`, run `pip-compile --generate-hashes --strip-extras --allow-unsafe` on them (the dev file is compiled against `requirements.txt` with a `-c` constraint and then gets `-r requirements.txt` as its first line).

## License

MIT; see `LICENSE`.
