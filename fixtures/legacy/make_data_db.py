"""Make the ``data.db`` fixtures from the real 2.x SQLite files in the 2.1.3 sources.

The archive's ``data/data.db`` is an empty 2.x database (schema only, made by 2.x's SQLAlchemy
``metadata.create_all``). ``v2-data-db/data.db`` is a copy of it with rows added here through
plain SQLite, in the forms 2.x's SQLAlchemy wrote them: times as naive local ``YYYY-MM-DD
HH:MM:SS[.ffffff]`` text, booleans as 0/1, passwords as unsalted MD5 hex. ``testdata.db`` (one
memory, no records or users, an older schema) is copied unchanged to ``v2-testdata-db/data.db``.

The 2.1.3 sources were removed from this repository in step 09 (see ``PROVENANCE.md``): check out
the commit it names and pass the folder ``companion-tools/memoryserves/MemoryServes`` as the one
argument. Run it from the repository root (``py -3.12 fixtures/legacy/make_data_db.py <folder>``);
it refuses to overwrite existing fixtures. Expected counts are in ``README.md``.
"""

import hashlib
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "legacy" / "MemoryServes"  # removed in step 09
HERE = Path(__file__).resolve().parent

PASSWORDS = {"admin": "admin-pass", "taro": "taro-pass", "guest": "guest-pass"}  # test values

MEMORIES = [
    # id, name, size, creator, created_on, memtype, modified_by, modified_on, client, source_language,
    # target_language, notes, normalize_case, normalize_width, normalize_hira
    (1, "日本語 TM", 3, "admin", "2010-04-05 09:30:15.250000", "m", "admin", "2011-12-31 23:59:59",
     "ACME", "Japanese", "English", "notes", 1, 1, 1),
    (2, "Second TM", 1, "taro", "2009-07-12 11:26:43.0", "m", "taro", "2009-07-12 11:26:43.0",
     "", "Default", "Default", None, 0, 0, 0),
    (5, "Glossary", 1, "admin", "2012-07-01 00:00:01", "g", None, None, None, "Japanese", "English", "", 1, 1, 1),
]  # fmt: skip

RECORDS = [
    # id, source, trans, source_cmp, trans_cmp, context, created_by, modified_by, date_created,
    # last_modified, reliability, validated, ref_count, memory_id
    (1, "日本語のテキスト", "Japanese text", "日本語のテキスト", "japanese text", "ctx", "taro", "taro",
     "2010-04-05 09:30:15.250000", "2011-12-31 23:59:59", 7, 1, 3, 1),
    (2, "ﾊﾝｶｸ and ＦＵＬＬ", "half and full", "ハンカク and full", "half and full", None, "taro", "admin",
     "2012-07-01 00:00:01", "2012-07-01 00:00:01", 0, 0, 0, 1),
    (3, "𠀋 astral", "astral 𠀋", "𠀋 astral", "astral 𠀋", "", "admin", "admin",
     "2010-04-05 09:30:15", "2010-04-05 09:30:15", 9, 0, 1, 1),
    (4, "spam", "eggs", "spam", "eggs", "", "taro", "taro", "2009-07-12 11:26:43.0", "2009-07-12 11:26:43.0",
     5, 1, 0, 2),
    (9, "用語", "term", "用語", "term", "", "admin", "admin", "2012-07-01 00:00:01", "2012-07-01 00:00:01",
     0, 0, 0, 5),
    (10, "orphan", "no memory", "orphan", "no memory", "", "admin", "admin", None, None, 0, 0, 0, 99),
]  # fmt: skip

USERS = [
    (1, "admin", "admin", hashlib.md5(PASSWORDS["admin"].encode()).hexdigest(), ""),
    (2, "taro", "user", hashlib.md5(PASSWORDS["taro"].encode()).hexdigest(), "192.168.0.5"),
    (4, "guest", "guest", hashlib.md5(PASSWORDS["guest"].encode()).hexdigest(), ""),
]

LOG = [
    (1, "info", "2010-04-05 09:30:15", "User 'admin' logged in", "admin"),
    (2, "warn", "2011-12-31 23:59:59.000001", "Something odd", ""),
]


def main() -> int:
    targets = [HERE / "v2-data-db" / "data.db", HERE / "v2-testdata-db" / "data.db"]
    if any(t.exists() for t in targets):
        print("The data.db fixtures already exist; delete them first to remake them.", file=sys.stderr)
        return 1
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ARCHIVE / "testdata.db", targets[1])
    shutil.copyfile(ARCHIVE / "data" / "data.db", targets[0])
    con = sqlite3.connect(targets[0])
    with con:
        con.executemany("INSERT INTO memories VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", MEMORIES)
        con.execute("PRAGMA foreign_keys=OFF")  # record 10 names a memory that doesn't exist
        con.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", RECORDS)
        con.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?)", USERS)
        con.executemany('INSERT INTO log (id, severity, "when", message, user) VALUES (?, ?, ?, ?, ?)', LOG)
    con.close()
    for target in targets:
        print(target.relative_to(ROOT), hashlib.sha256(target.read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main())
