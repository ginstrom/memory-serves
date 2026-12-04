# Memory Serves 2.x data fixtures

Used by `tests/test_legacy_import.py` (step 06, contract C8). Tests copy a fixture folder into
`tmp_path` before importing it; the files here are never opened for writing.

| Folder | Made by | Source | Memories | Glossaries | Records | Users |
|---|---|---|---|---|---|---|
| `v2-data-db/` | `make_data_db.py` (Python 3) | `data.db` | 2 | 1 | 5 | 3 |
| `v2-testdata-db/` | `make_data_db.py` (copy) | `data.db` | 1 | 0 | 0 | 0 |
| `v2-pickle/` | `make_v2_pickles.py` (Python 2.7) | `data.pk` | 2 | 1 | 5 | 3 |
| `v2-pickle-onetrans/` | `make_v2_pickles.py` (Python 2.7) | `data.pk` | 2 | 1 | 5 | 3 |

The malicious pickle (a `__reduce__` that calls `os.system`) is built at test time and never
committed.

## Test passwords

These are test values for the fixtures' users only. Each fixture stores them as 2.x did, as
unsalted MD5 hex; the import keeps them as `md5$<hex>`.

| User | Role in the fixture | Role after import | Password |
|---|---|---|---|
| `admin` (id 1) | `admin` | `admin` | `admin-pass` |
| `taro` (id 2) | `user` | `user` | `taro-pass` |
| `guest` (id 4) | `superuser` in `v2-pickle*`, `guest` in `v2-data-db` | `user` / `guest` | `guest-pass` |

## `v2-data-db/` and `v2-testdata-db/`

Real 2.x SQLite files from the archive (`legacy/MemoryServes/data/data.db` and
`legacy/MemoryServes/testdata.db`, 11,264 bytes each, made by 2.x's SQLAlchemy). The archive's
`data.db` is schema only, so `make_data_db.py` copies it and adds rows with Python 3 `sqlite3`
in the forms 2.x's SQLAlchemy wrote them (naive local times as text, booleans as 0/1, MD5
passwords): memories 1 and 2 and glossary 5, records 1-4 and 9 (Japanese, half- and full-width
text, a supplementary-plane character, a NULL context), record 10 whose memory doesn't exist
(skipped by the import), users 1, 2 and 4, and two log entries. There is no `prefs.pickle`, so
the 2.x default preferences apply (every role has every privilege). `testdata.db` (an older
schema with `TIMESTAMP` columns: one memory, `foo`) is copied unchanged.

Made on 2026-12-04 with:

```
py -3.12 fixtures/legacy/make_data_db.py
```

```
a0b0fa7e127dc25ddb2f09aecc4bf2e859239e87c6796b740107ab2c4364146b  v2-data-db/data.db
a317fe532f5f5c1c391f2d364c4a60b4334979be3dbe7c65f585a4edd7f2f912  v2-testdata-db/data.db
```

## `v2-pickle/` and `v2-pickle-onetrans/`

Each holds `data.pk` and `prefs.pickle`, written by **Python 2.7 running 2.1.3's own code**:
`make_v2_pickles.py` imports `settings`, `model` and `dataloader` from a copy of
`legacy/MemoryServes`, fills `model.Data`, and saves with `dataloader.do_save` (`cPickle`
protocol 2, `fast = True`) and `settings.serialize_prefs` (`cPickle` protocol 0 in Windows text
mode). Third-party modules 2.1.3 imports but the archive lacks (`sqlalchemy`, `winpaths`,
`normalizer`, `win32api`) are stubbed when missing; they affect only `source_cmp`/`trans_cmp`,
which the import ignores.

The data matches `dataset()` and `prefs()` in `tests/test_legacy_import.py`: memories 1
(`日本語 TM`, three records) and 2 (`Byte name`, a byte `str`, `notes` None) and glossary 5;
records with Japanese, half- and full-width text, a supplementary-plane character, a `None`
context, a byte `str` field, reliability 12 (clamped to 9), `validated` as the string `"False"`;
naive datetimes, one with microseconds; users 1, 2 and 4 (one with the unknown role `superuser`);
two log entries; non-default privileges (anon may only read; guest lacks `rec_delete`; no `user`
role stored); `data_folder` naming a folder that doesn't exist. `v2-pickle-onetrans` is the same
with `one_trans_per_source` on, so its records are keyed by source.

**Status: not made yet.** The tests that need these folders skip and name the missing files.
They are generated once on the Felix test VM with Python 2.7.18 (the maintainer OKed the
python.org download for that):

1. Into the VM's read-only share folder `ms06\` put `python-2.7.18.amd64.msi`,
   `make_v2_pickles.py`, `make_v2_pickles.cmd`, and the top-level `.py` files of
   `legacy/MemoryServes/` as `MemoryServes\*.py`.
2. In the VM, from an elevated Command Prompt: `\\VBOXSVR\share\ms06\make_v2_pickles.cmd`. It
   installs Python 2.7 to `C:\Python27` if needed, runs the generator in `C:\ms06`, and copies
   the output folders and the console log to `\\VBOXSVR\results\ms06-out`.
3. On the host, copy `v2-pickle/` and `v2-pickle-onetrans/` from the results share into this
   folder, run `python -m pytest tests/test_legacy_import.py` (the skips must become passes),
   and record the console log below.

```
(to be filled in after the VM run)
```
