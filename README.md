# Memory Serves

Memory Serves is a shared translation memory server for [Felix CAT](https://github.com/ginstrom/felix). It stores translation memories and glossaries on one machine and serves them to Felix clients over HTTP, with a web interface for managing memories, records and users. This repository is the Python 3 rescue of Memory Serves 2.1.3 (version 3.0.0 and later); see `PROVENANCE.md` for where the code came from.

## Development

Python 3.12 or later on Windows is required.

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check
```

The 2.x tests live in `tests/legacy/` and are marked `legacy_port`, so they are skipped ("2.x test awaiting port") until the code they cover has been ported. The original 2.x sources are kept untouched under `legacy/`.

The `requirements.in` and `requirements-dev.in` files list the direct dependencies. To refresh the hash-pinned `requirements.txt` and `requirements-dev.txt`, run `pip-compile --generate-hashes --strip-extras --allow-unsafe` on them (the dev file is compiled against `requirements.txt` with a `-c` constraint and then gets `-r requirements.txt` as its first line).

## License

MIT; see `LICENSE`.
