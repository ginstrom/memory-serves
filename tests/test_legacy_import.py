"""Step 06: importing Memory Serves 2.x data (contract C8).

Two kinds of 2.x input are used:

- Committed fixtures in ``fixtures/legacy/`` (see its README). ``v2-data-db`` and
  ``v2-testdata-db`` are real 2.x SQLite files. ``v2-pickle`` and ``v2-pickle-onetrans`` are made
  by Python 2.7 running 2.1.3's own ``dataloader.do_save``; tests that need them skip, naming the
  missing file, until they are committed.
- Pickles written at test time by ``tests/py2pickle.py``, a stand-in that emits the opcodes
  Python 2.7's ``cPickle`` wrote for the types 2.x saved. They let the mapping rules be tested
  case by case; the committed fixtures are what show the importer reads real 2.x output.
"""

import datetime
import hashlib
import os
import pickle
import sys
from pathlib import Path

import pytest

from memoryserves import legacy_import
from memoryserves.legacy_import import LegacyImportError
from tests.py2pickle import Py2Global, Py2Record, dumps0, dumps2

UTC = datetime.UTC
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "legacy"


def local_to_utc(naive: datetime.datetime) -> datetime.datetime:
    """The importer's rule for a 2.x naive time: server-local time, converted to UTC, whole seconds."""
    return naive.astimezone(UTC).replace(microsecond=0)


# ---------------------------------------------------------------------------- restricted unpickler


class Payload:
    """Pickles to a call of ``os.system`` that would create ``marker``."""

    def __init__(self, marker):
        self.marker = marker

    def __reduce__(self):
        return (os.system, (f'type nul > "{self.marker}"' if sys.platform == "win32" else f"touch '{self.marker}'",))


def test_unpickler_refuses_a_class_outside_the_allowlist(tmp_path):
    marker = tmp_path / "pwned.txt"
    data = pickle.dumps({"memories": {}, "users": Payload(marker)}, protocol=2)
    with pytest.raises(pickle.UnpicklingError, match="system"):
        legacy_import.loads(data)
    assert not marker.exists()


@pytest.mark.parametrize(("module", "name"), [
    ("os", "system"), ("nt", "system"), ("posix", "system"), ("subprocess", "Popen"),
    ("__builtin__", "eval"), ("builtins", "eval"), ("__builtin__", "getattr"), ("copy_reg", "__newobj__"),
    ("model", "Data"), ("model", "TranslationMemory"), ("datetime", "timedelta"),
])  # fmt: skip
def test_unpickler_refuses_every_other_global(module, name):
    with pytest.raises(pickle.UnpicklingError):
        legacy_import.loads(dumps2(Py2Global(module, name, ("x",))))


def test_unpickler_allows_the_2x_builtins():
    data = dumps2([Py2Global("__builtin__", "set", ([1, 2],)), Py2Global("__builtin__", "list", ((3,),)),
                   Py2Global("__builtin__", "tuple", ([4],)), Py2Global("__builtin__", "dict", ())])  # fmt: skip
    assert legacy_import.loads(data) == [{1, 2}, [3], (4,), {}]


def test_unpickler_maps_copy_reg_reconstructor():
    """2.x wrote ``copy_reg._reconstructor`` for old-protocol objects; only allowlisted classes."""
    disallowed = b"\x80\x02ccopy_reg\n_reconstructor\ncos\n_wrap_close\nc__builtin__\nobject\nN\x87R."
    with pytest.raises(pickle.UnpicklingError, match="_wrap_close"):
        legacy_import.loads(disallowed)
    allowed = b"\x80\x02ccopy_reg\n_reconstructor\nc__builtin__\nlist\nc__builtin__\nlist\n]\x87R."
    assert legacy_import.loads(allowed) == []


def test_unpickler_reads_records_and_times():
    when = datetime.datetime(2010, 10, 9, 8, 7, 6, 5000)
    data = dumps2({"r": Py2Record({"source": "s", "date_created": when}), "d": datetime.date(2009, 1, 2)})
    loaded = legacy_import.loads(data)
    assert isinstance(loaded["r"], legacy_import.LegacyRecord)
    assert loaded["r"].fields == {"source": "s", "date_created": when}
    assert loaded["d"] == datetime.date(2009, 1, 2)


def test_unpickler_accepts_the_package_module_name():
    """``dataloader.load_pickle_data``: old pickles name ``model`` or ``MemoryServes.model``."""
    loaded = legacy_import.loads(dumps2([Py2Record({"source": "a"}, module="MemoryServes.model")]))
    assert loaded[0].fields == {"source": "a"}


def test_byte_strings_become_text():
    """A 2.x ``str`` is UTF-8 (2.x ``make_unicode``), else Latin-1; ``unicode`` is kept as is."""
    data = dumps2({b"utf8": "日本語".encode(), b"latin": b"caf\xe9", b"key": "ｶﾀｶﾅ", "lone": "a\ud800b",
                   "astral": "\U0002000b"})  # fmt: skip
    assert legacy_import.loads(data) == {
        "utf8": "日本語", "latin": "café", "key": "ｶﾀｶﾅ", "lone": "a\ud800b", "astral": "\U0002000b",
    }  # fmt: skip


def test_garbage_is_an_unpickling_error():
    with pytest.raises(pickle.UnpicklingError):
        legacy_import.loads(b"\x80\x02this is not a pickle")


def test_protocol_0_prefs_written_in_windows_text_mode():
    prefs = {b"normalize_case": False, b"data_folder": "C:\\ProgramData\\MemoryServes\\data\n\r",
             b"user_privs": {b"anon": {b"tm_read": True, b"site_admin": False}, b"user": {b"tm_read": True}}}  # fmt: skip
    loaded = legacy_import.loads(dumps0(prefs, text_mode=True), text_mode=True)
    assert loaded == {"normalize_case": False, "data_folder": "C:\\ProgramData\\MemoryServes\\data\n\r",
                      "user_privs": {"anon": {"tm_read": True, "site_admin": False}, "user": {"tm_read": True}}}  # fmt: skip



# ---------------------------------------------------------------------------- a 2.x data set (stand-in)

T1 = datetime.datetime(2010, 4, 5, 9, 30, 15, 250000)  # naive, as 2.x stored them
T2 = datetime.datetime(2011, 12, 31, 23, 59, 59)
T3 = datetime.datetime(2012, 7, 1, 0, 0, 1)
# What the 2.x prefs name as data_folder: a folder no machine has, so tests never look outside tmp_path.
ABSENT_2X_FOLDER = "C:\\memoryserves-2x-fixture\\no-such-folder\\data"
PASSWORDS = {"admin": "admin-pass", "taro": "taro-pass", "guest": "guest-pass"}


def md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def k(d: dict) -> dict:
    """2.x built these dicts with ``dict(name=...)``: their keys are ``str`` (bytes here)."""
    return {key.encode("ascii") if isinstance(key, str) else key: value for key, value in d.items()}


def record(id, memory_id, source, trans, **fields):
    """A pickled 2.x ``MemoryRecord``: ``__getstate__`` gives all 14 fields."""
    state = {"source": source, "trans": trans, "source_cmp": source.lower(), "trans_cmp": trans.lower(), "context": "",
                 "date_created": T1, "last_modified": T2, "reliability": 0, "validated": False, "ref_count": 0,
                 "created_by": "taro", "modified_by": "taro", "id": id, "memory_id": memory_id}  # fmt: skip
    state.update(fields)
    return Py2Record(k(state))


def memory(id, name, memtype, records, **fields):
    mem = {"name": name, "memtype": memtype, "creator": "admin", "created_on": T1, "client": "ACME", "source_language": "Japanese",
               "target_language": "English", "notes": "", "modified_by": "admin", "modified_on": T2, "normalize_case": True,
               "normalize_width": True, "normalize_hira": True, "id": id}  # fmt: skip
    mem.update(fields)
    mem["records"] = {}
    for r in records:
        key = (r.state[b"source"], r.state[b"trans"])
        # A repeated key can only come from a data quirk (a key made under other rules).
        mem["records"][key if key not in mem["records"] else (*key, r.state[b"id"])] = r
    return k(mem)


def dataset():
    """What ``dataloader.get_data`` returned: two memories, one glossary, users and log."""
    memories = {
        1: memory(1, "日本語 TM", "m", [
            record(1, 1, "日本語のテキスト", "Japanese text", context="ctx", reliability=7, validated=True, ref_count=3),
            record(2, 1, "ﾊﾝｶｸ and ＦＵＬＬ", "half and full", context=None, date_created=T3, last_modified=T3),
            record(3, 1, "𠀋 astral", "astral 𠀋", created_by=b"bytes-user", modified_by="caf\xe9"),
        ]),
        2: memory(2, b"Byte name", "m", [record(4, 2, "spam", "eggs", reliability=12)], notes=None),
        5: memory(5, "Glossary", "g", [record(9, 5, "用語", "term", validated="False")]),
    }
    users = {
        1: k({"id": 1, "name": "admin", "role": "admin", "password": md5(PASSWORDS["admin"]), "ip": ""}),
        2: k({"id": 2, "name": "taro", "role": "user", "password": md5(PASSWORDS["taro"]), "ip": "192.168.0.5"}),
        4: k({"id": 4, "name": "guest", "role": "superuser", "password": md5(PASSWORDS["guest"]), "ip": ""}),
    }
    log = [k({"severity": "info", "when": T1, "message": "User 'admin' logged in", "user": "admin"}),
           k({"severity": "warn", "when": T2, "message": b"Byte message", "user": ""})]  # fmt: skip
    return k({"memories": memories, "users": users, "log": log, "next_id": 10})


def prefs(**overrides):
    keys = ["site_admin", "tm_create", "tm_read", "tm_update", "tm_delete", "rec_create", "rec_read", "rec_update", "rec_delete"]
    privs = {role: {p: True for p in keys} for role in ("admin", "user", "guest", "anon")}
    privs["anon"] = {p: p in ("tm_read", "rec_read") for p in keys}
    del privs["guest"]["rec_delete"]  # a privilege 2.x never stored
    del privs["user"]  # a role 2.x never stored
    values = {"normalize_case": False, "normalize_hira": True, "normalize_width": False, "show_systray_icon": False,
                  "one_trans_per_source": False, "data_folder": ABSENT_2X_FOLDER,
                  "user_privs": {r.encode(): k(v) for r, v in privs.items()}}  # fmt: skip
    values.update(overrides)
    return k(values)


@pytest.fixture(params=["stand-in", "v2-pickle"])
def pk(request, tmp_path):
    """A 2.x data folder with ``dataset()`` and ``prefs()``: written by the stand-in, or the
    committed ``fixtures/legacy/v2-pickle`` made from the same values by Python 2.7."""
    if request.param == "stand-in":
        return write_2x(tmp_path / "data")
    return committed(request.param, tmp_path)


def committed(name, tmp_path):
    """A tmp_path copy of the committed fixture folder ``name``; skips while it isn't committed."""
    import shutil

    source = FIXTURES / name
    missing = [f"fixtures/legacy/{name}/{f}" for f in ("data.pk", "prefs.pickle") if not (source / f).is_file()]
    if missing and name.startswith("v2-pickle"):
        pytest.skip(f"{', '.join(missing)} not committed yet: made by Python 2.7 on the test VM (see fixtures/legacy/README.md)")
    return Path(shutil.copytree(source, tmp_path / name))


def write_2x(folder, data=None, prefs_values=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "data.pk").write_bytes(dumps2(dataset() if data is None else data))
    if prefs_values is not False:
        (folder / "prefs.pickle").write_bytes(dumps0(prefs() if prefs_values is None else prefs_values, text_mode=True))
    return folder


def digests(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


@pytest.fixture
def opened(tmp_path):
    """Open stores under tmp_path and close them at the end."""
    from memoryserves.store import Store

    stores = []

    def open_(path):
        stores.append(Store.open(path))
        return stores[-1]

    yield open_
    for s in stores:
        s.close()


# ---------------------------------------------------------------------------- run(): data.pk


def test_run_returns_none_without_2x_data(tmp_path):
    assert legacy_import.run(tmp_path, tmp_path / "memoryserves.db") is None
    assert list(tmp_path.iterdir()) == []


def test_pickle_import_reports_counts(pk):
    data = pk
    report = legacy_import.run(data, data / "memoryserves.db")
    assert (report.source, report.memories, report.glossaries, report.records, report.users) == ("data.pk", 2, 1, 5, 3)
    assert report.imported_at.tzinfo is not None
    assert (data / "memoryserves.db").exists()
    assert not (data / "memoryserves.db.importing").exists()


def test_pickle_import_keeps_memories(pk, opened):
    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    memories = {m.id: m for m in store.list_memories()}
    assert sorted(memories) == [1, 2, 5]
    first = memories[1]
    assert (first.name, first.memtype, first.creator, first.client) == ("日本語 TM", "m", "admin", "ACME")
    assert (first.source_language, first.target_language, first.modified_by) == ("Japanese", "English", "admin")
    assert first.created_on == local_to_utc(T1)
    assert first.modified_on == local_to_utc(T2)
    assert memories[2].name == "Byte name"
    assert memories[2].notes == ""
    assert memories[5].memtype == "g"


def test_pickle_import_keeps_records(pk, opened):
    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    records = {r.id: r for m in store.list_memories() for r in store.list_records(m.id, 0, 100)}
    assert sorted(records) == [1, 2, 3, 4, 9]
    one = records[1]
    assert (one.memory_id, one.source, one.trans, one.context) == (1, "日本語のテキスト", "Japanese text", "ctx")
    assert (one.reliability, one.validated, one.ref_count) == (7, True, 3)
    assert (one.created_by, one.modified_by) == ("taro", "taro")
    assert one.date_created == local_to_utc(T1)
    assert one.last_modified == local_to_utc(T2)
    assert records[2].source == "ﾊﾝｶｸ and ＦＵＬＬ"
    assert records[2].context == ""  # None
    assert records[2].date_created == records[2].last_modified == local_to_utc(T3)
    assert (records[3].source, records[3].trans) == ("𠀋 astral", "astral 𠀋")
    assert (records[3].created_by, records[3].modified_by) == ("bytes-user", "café")
    assert records[4].reliability == 9  # clamped
    assert (records[9].memory_id, records[9].validated) == (5, False)


def test_pickle_import_keeps_users_with_md5_hashes(pk, opened):
    from memoryserves import auth

    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    users = {u.id: u for u in store.list_users()}
    assert {i: (u.name, u.role, u.ip) for i, u in users.items()} == {
        1: ("admin", "admin", ""), 2: ("taro", "user", "192.168.0.5"), 4: ("guest", "user", ""),
    }  # fmt: skip
    assert users[2].password_hash == "md5$" + md5(PASSWORDS["taro"])
    for user in users.values():
        assert auth.verify_password(PASSWORDS[user.name], user.password_hash) == (True, True)
    messages = [e.message for e in store.list_log()]
    assert any("guest" in m and "superuser" in m for m in messages), messages


def test_pickle_import_keeps_the_log(pk, opened):
    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    entries = list(reversed(store.list_log()))
    assert [(e.severity, e.at, e.message, e.user) for e in entries[:2]] == [
        ("info", local_to_utc(T1), "User 'admin' logged in", "admin"),
        ("warn", local_to_utc(T2), "Byte message", ""),
    ]


def test_pickle_import_settings_come_from_the_prefs(pk, opened):
    from memoryserves import auth

    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    assert [store.get_setting(key) for key in ("normalize_case", "normalize_width", "normalize_hira")] == [False, False, True]
    assert store.get_setting("one_trans_per_source") is False
    assert store.get_setting("show_systray_icon") is False
    privileges = store.get_setting("privileges")
    assert set(privileges) == set(auth.ROLES)
    assert all(set(p) == set(auth.PRIVILEGES) for p in privileges.values())
    assert all(privileges["admin"].values())
    assert not any(privileges["user"].values())  # the role wasn't in the prefs
    assert privileges["guest"]["rec_delete"] is False and privileges["guest"]["tm_delete"] is True
    assert [p for p, on in privileges["anon"].items() if on] == ["tm_read", "rec_read"]


def test_pickle_import_stores_the_report(pk, opened):
    data = pk
    report = legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    assert store.get_setting("legacy_import_report") == {
        "source": "data.pk", "memories": 2, "glossaries": 1, "records": 5, "users": 3,
        "imported_at": report.imported_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "anon_site_admin": False,
    }  # fmt: skip
    assert store.get_setting("data_folder") == str(data)


def test_without_prefs_the_2x_defaults_apply(tmp_path, opened):
    """2.x ran with ``get_default_prefs`` when it had no prefs file: every role had every privilege."""
    from memoryserves import auth

    data = write_2x(tmp_path / "data", prefs_values=False)
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    assert store.get_setting("privileges") == {r: {p: True for p in auth.PRIVILEGES} for r in auth.ROLES}
    assert [store.get_setting(key) for key in ("normalize_case", "normalize_width", "normalize_hira")] == [True] * 3
    assert store.get_setting("one_trans_per_source") is False


def test_new_ids_follow_the_imported_ones(pk, opened):
    data = pk
    legacy_import.run(data, data / "memoryserves.db")
    store = opened(data / "memoryserves.db")
    rec, created = store.upsert_record(1, {"source": "new", "trans": "neu"})
    assert created and rec.id > 9
    assert store.create_memory({"name": "new", "memtype": "m"}).id > 5
    assert store.create_user("new", "user", "md5$").id > 4


# ---------------------------------------------------------------------------- run(): repairs


def one_memory(*records, fields=None):
    data = dataset()
    data[b"memories"] = {1: memory(1, "TM", "m", list(records))}
    data[b"memories"][1].update(k(fields or {}))
    return data


def imported_records(tmp_path, opened, data, prefs_values=None):
    folder = write_2x(tmp_path / "data", data, prefs_values)
    report = legacy_import.run(folder, folder / "memoryserves.db")
    store = opened(folder / "memoryserves.db")
    return report, store, {r.id: r for m in store.list_memories() for r in store.list_records(m.id, 0, 100)}


def test_duplicate_keys_keep_the_later_modified_record(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b", last_modified=T3), record(2, 1, "a", "b", last_modified=T1),
                      record(3, 1, "c", "d"))  # fmt: skip
    report, store, records = imported_records(tmp_path, opened, data)
    assert sorted(records) == [1, 3]
    assert report.records == 2
    assert any("record 2" in e.message and "same key" in e.message for e in store.list_log())


def test_one_translation_per_source_keys_by_source(tmp_path, opened):
    """``v2-pickle-onetrans``: records keyed by source; the prefs setting carries over."""
    data = one_memory(record(1, 1, "a", "old", last_modified=T1), record(2, 1, "a", "new", last_modified=T2))
    data[b"memories"][1][b"records"] = {r.state[b"source"]: r for r in data[b"memories"][1][b"records"].values()}
    data[b"memories"][1][b"records"]["a2"] = record(1, 1, "a", "old", last_modified=T1)
    _report, store, records = imported_records(tmp_path, opened, data, prefs(one_trans_per_source=True))
    assert {i: r.trans for i, r in records.items()} == {2: "new"}
    assert store.get_setting("one_trans_per_source") is True


def test_records_without_source_or_translation_are_skipped(tmp_path, opened):
    data = one_memory(record(1, 1, "", "b"), record(2, 1, "a", ""), record(3, 1, "a", "b"))
    report, _store, records = imported_records(tmp_path, opened, data)
    assert sorted(records) == [3]
    assert report.records == 1


def test_missing_and_repeated_record_ids_get_new_ones(tmp_path, opened):
    data = dataset()
    data[b"memories"] = {1: memory(1, "TM", "m", [record(0, 1, "a", "b"), record(7, 1, "c", "d")]),
                         2: memory(2, "TM2", "m", [record(7, 2, "e", "f")])}  # fmt: skip
    _, _, records = imported_records(tmp_path, opened, data)
    # New ids start at the 2.x next_id (10), as 2.x would have given them.
    assert {(r.memory_id, r.source): i for i, r in records.items()} == {(1, "c"): 7, (1, "a"): 10, (2, "e"): 11}


def test_record_dicts_tuple_and_text_dates(tmp_path, opened):
    """2.x ``massage_records``/``massage_dates``: dict records, a non-int ``memory_id``, time tuples."""
    plain = k({"source": "x", "trans": "y", "memory_id": "foo", "id": 4, "date_created": (2010, 10, 9, 8, 7, 6),
                   "last_modified": "2008/03/13 09:41:45", "validated": "true"})  # fmt: skip
    data = one_memory()
    data[b"memories"][1][b"records"] = {("x", "y"): plain}
    _, _, records = imported_records(tmp_path, opened, data)
    rec = records[4]
    assert (rec.memory_id, rec.validated) == (1, True)
    assert rec.date_created == local_to_utc(datetime.datetime(2010, 10, 9, 8, 7, 6))
    assert rec.last_modified == local_to_utc(datetime.datetime(2008, 3, 13, 9, 41, 45))


def test_unreadable_times_are_left_empty(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b", date_created="??:00:00 00:00:00", last_modified=None))
    _, _, records = imported_records(tmp_path, opened, data)
    assert (records[1].date_created, records[1].last_modified) == (None, None)


def test_times_before_1970_still_import(tmp_path, opened):
    old = datetime.datetime(1960, 1, 1, 12, 0, 0)
    _, _, records = imported_records(tmp_path, opened, one_memory(record(1, 1, "a", "b", date_created=old)))
    assert records[1].date_created.year in (1959, 1960)


def test_memory_without_name_or_with_unknown_type(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b"), fields={"name": "", "memtype": "x"})
    _, store, _ = imported_records(tmp_path, opened, data)
    assert [(m.name, m.memtype) for m in store.list_memories()] == [("Memory 1", "m")]


def test_users_with_repeated_names_keep_the_first(tmp_path, opened):
    data = dataset()
    data[b"users"][9] = k({"id": 9, "name": "taro", "role": "admin", "password": md5("x"), "ip": ""})
    _, store, _ = imported_records(tmp_path, opened, data)
    assert store.get_user_by_name("taro").id == 2
    assert len(store.list_users()) == 3


# ---------------------------------------------------------------------------- run(): where the data is


def test_data_pk_wins_over_data_db(tmp_path):
    import shutil

    folder = write_2x(tmp_path / "data")
    shutil.copy(FIXTURES / "v2-data-db" / "data.db", folder / "data.db")
    assert legacy_import.run(folder, folder / "memoryserves.db").source == "data.pk"


def test_prefs_data_folder_names_where_data_pk_is(tmp_path):
    """2.x saved ``data.pk`` in the preferences' ``data_folder``; the prefs stay in the default folder."""
    elsewhere = write_2x(tmp_path / "elsewhere", prefs_values=False)
    default = tmp_path / "default"
    default.mkdir()
    (default / "prefs.pickle").write_bytes(dumps0(prefs(data_folder=str(elsewhere)), text_mode=True))
    report = legacy_import.run(default, default / "memoryserves.db")
    assert (report.source, report.records) == ("data.pk", 5)
    assert not (elsewhere / "memoryserves.db").exists()


def test_prefs_naming_a_missing_folder_fall_back_to_the_default(tmp_path):
    folder = write_2x(tmp_path / "data", prefs_values=prefs(data_folder=str(tmp_path / "gone")))
    assert legacy_import.run(folder, folder / "memoryserves.db").source == "data.pk"


# ---------------------------------------------------------------------------- run(): failures


def test_originals_are_unchanged(pk, tmp_path):
    folder = pk
    before = digests(folder)
    store_path = tmp_path / "memoryserves.db"
    legacy_import.run(folder, store_path)
    assert digests(folder) == before


def test_malicious_pickle_imports_nothing(tmp_path):
    marker = tmp_path / "pwned.txt"
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "data.pk").write_bytes(pickle.dumps({"memories": {1: Payload(marker)}}, protocol=2))
    before = digests(folder)
    with pytest.raises(LegacyImportError, match="not allowed"):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert not marker.exists()
    assert sorted(p.name for p in folder.iterdir()) == ["data.pk"]
    assert digests(folder) == before


def test_corrupt_pickle_is_an_import_error(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "data.pk").write_bytes(dumps2(dataset())[:200])
    with pytest.raises(LegacyImportError):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert sorted(p.name for p in folder.iterdir()) == ["data.pk"]


def test_a_pickle_of_something_else_is_an_import_error(tmp_path):
    folder = write_2x(tmp_path / "data", data=[1, 2, 3])
    with pytest.raises(LegacyImportError, match="not a Memory Serves 2.x data file"):
        legacy_import.run(folder, folder / "memoryserves.db")


def test_a_failure_while_writing_leaves_nothing(tmp_path, monkeypatch):
    from memoryserves.store import Store

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(Store, "bulk_load", boom)
    folder = write_2x(tmp_path / "data")
    before = digests(folder)
    with pytest.raises(LegacyImportError, match="disk full"):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert sorted(p.name for p in folder.iterdir()) == ["data.pk", "prefs.pickle"]
    assert digests(folder) == before


def test_a_stale_importing_file_is_replaced(tmp_path):
    folder = write_2x(tmp_path / "data")
    (folder / "memoryserves.db.importing").write_bytes(b"left over from a crash")
    assert legacy_import.run(folder, folder / "memoryserves.db").records == 5
    assert not (folder / "memoryserves.db.importing").exists()


def test_an_existing_store_is_never_overwritten(tmp_path):
    folder = write_2x(tmp_path / "data")
    (folder / "memoryserves.db").write_bytes(b"mine")
    with pytest.raises(LegacyImportError, match="already exists"):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert (folder / "memoryserves.db").read_bytes() == b"mine"


def test_committed_one_translation_per_source_fixture(tmp_path, opened):
    """``v2-pickle-onetrans``: the same data saved with ``one_trans_per_source`` (records keyed by source)."""
    folder = committed("v2-pickle-onetrans", tmp_path)
    report = legacy_import.run(folder, folder / "memoryserves.db")
    assert (report.memories, report.glossaries, report.records, report.users) == (2, 1, 5, 3)
    store = opened(folder / "memoryserves.db")
    assert store.get_setting("one_trans_per_source") is True


# ---------------------------------------------------------------------------- run(): data.db


def test_sqlite_import(tmp_path, opened):
    from memoryserves import auth

    folder = committed("v2-data-db", tmp_path)
    before = digests(folder)
    report = legacy_import.run(folder, tmp_path / "memoryserves.db")
    assert digests(folder) == before
    assert (report.source, report.memories, report.glossaries, report.records, report.users) == ("data.db", 2, 1, 5, 3)
    store = opened(tmp_path / "memoryserves.db")
    memories = {m.id: m for m in store.list_memories()}
    assert {i: (m.name, m.memtype) for i, m in memories.items()} == {1: ("日本語 TM", "m"), 2: ("Second TM", "m"),
                                                                     5: ("Glossary", "g")}  # fmt: skip
    assert memories[1].created_on == local_to_utc(datetime.datetime(2010, 4, 5, 9, 30, 15))
    assert memories[2].modified_on == local_to_utc(datetime.datetime(2009, 7, 12, 11, 26, 43))
    assert (memories[2].notes, memories[5].modified_by, memories[5].modified_on) == ("", "", None)
    records = {r.id: r for m in memories for r in store.list_records(m, 0, 100)}
    assert sorted(records) == [1, 2, 3, 4, 9]  # 10 names a memory that doesn't exist
    one = records[1]
    assert (one.memory_id, one.source, one.trans, one.context) == (1, "日本語のテキスト", "Japanese text", "ctx")
    assert (one.reliability, one.validated, one.ref_count, one.created_by) == (7, True, 3, "taro")
    assert one.last_modified == local_to_utc(datetime.datetime(2011, 12, 31, 23, 59, 59))
    assert (records[2].source, records[2].context, records[2].modified_by) == ("ﾊﾝｶｸ and ＦＵＬＬ", "", "admin")
    assert records[3].source == "𠀋 astral"
    assert (records[4].memory_id, records[9].memory_id) == (2, 5)
    users = {u.name: u for u in store.list_users()}
    assert {n: (u.id, u.role, u.ip) for n, u in users.items()} == {
        "admin": (1, "admin", ""), "taro": (2, "user", "192.168.0.5"), "guest": (4, "guest", ""),
    }  # fmt: skip
    for name, user in users.items():
        assert auth.verify_password(PASSWORDS[name], user.password_hash) == (True, True)
    entries = list(reversed(store.list_log()))
    assert [(e.severity, e.message) for e in entries[:2]] == [("info", "User 'admin' logged in"), ("warn", "Something odd")]
    assert store.get_setting("privileges") == {r: {p: True for p in auth.PRIVILEGES} for r in auth.ROLES}  # no prefs


def test_sqlite_import_of_the_older_schema(tmp_path, opened):
    folder = committed("v2-testdata-db", tmp_path)
    report = legacy_import.run(folder, tmp_path / "memoryserves.db")
    assert (report.source, report.memories, report.glossaries, report.records, report.users) == ("data.db", 1, 0, 0, 0)
    store = opened(tmp_path / "memoryserves.db")
    assert [(m.id, m.name, m.source_language) for m in store.list_memories()] == [(1, "foo", "Default")]


def test_a_broken_data_db_is_an_import_error(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "data.db").write_bytes(b"not a database" * 100)
    with pytest.raises(LegacyImportError):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert sorted(p.name for p in folder.iterdir()) == ["data.db"]


# ---------------------------------------------------------------------------- startup hook (app.py)


def test_hook_imports_on_first_start_and_logs_the_banner(tmp_path, caplog):
    from memoryserves import app

    folder = write_2x(tmp_path / "data")
    with caplog.at_level("INFO", logger="memoryserves.app"):
        report = app.run_legacy_import_if_needed(folder, folder / "memoryserves.db")
    assert report.records == 5
    assert report.banner() in caplog.text
    assert report.banner().startswith("Imported 2 memories, 1 glossaries, 5 records and 3 users from Memory Serves 2.x on ")


def test_hook_does_nothing_once_the_store_exists(tmp_path, opened):
    from memoryserves import app

    folder = write_2x(tmp_path / "data")
    opened(folder / "memoryserves.db")
    assert app.run_legacy_import_if_needed(folder, folder / "memoryserves.db") is None
    assert opened(folder / "memoryserves.db").list_memories() == []


def test_open_store_without_2x_data_creates_an_empty_store(tmp_path):
    from memoryserves import app

    store, error = app.open_store(tmp_path, tmp_path / "memoryserves.db")
    try:
        assert error is None
        assert store.list_memories() == [] and store.get_setting("legacy_import_report") is None
    finally:
        store.close()


def test_open_store_after_a_failed_import_has_no_store(tmp_path, caplog):
    from memoryserves import app

    folder = write_corrupt(tmp_path / "data")
    with caplog.at_level("ERROR"):
        store, error = app.open_store(folder, folder / "memoryserves.db")
    assert store is None
    assert "data.pk" in error
    assert not (folder / "memoryserves.db").exists()
    assert "Traceback" in caplog.text or caplog.records[-1].exc_info


def write_corrupt(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "data.pk").write_bytes(dumps2(dataset())[:300])
    return folder


# ---------------------------------------------------------------------------- web: modes, retry, admin action


def client_for(folder):
    """An app client for the data folder as ``app.start`` would open it."""
    from memoryserves import app
    from tests.conftest import AppClient

    store, error = app.open_store(folder, folder / app.STORE_NAME)
    state = app.AppState(store=store, data_folder=folder, import_error=error)
    return AppClient(state, app.build_tree(state))


@pytest.fixture
def clients():
    made = []

    def make(folder):
        made.append(client_for(folder))
        return made[-1]

    yield make
    for client in made:
        if client.state.store is not None:
            client.state.store.close()


def retry(client, **kwargs):
    return client.submit("/admin/importlegacy", **kwargs)


def test_home_page_shows_the_import_banner(tmp_path, clients):
    client = clients(write_2x(tmp_path / "data"))
    page = client.get("/")
    assert page.status == 200
    assert "Imported 2 memories, 1 glossaries, 5 records and 3 users from Memory Serves 2.x on " in page.text
    assert "The original files were not changed." in page.text


def test_import_failed_mode_shows_the_error_on_every_page(tmp_path, clients):
    folder = write_corrupt(tmp_path / "data")
    client = clients(folder)
    for path in ("/", "/memories/", "/users/login/", "/admin/", "/help"):
        page = client.get(path)
        assert page.status == 503, path
        assert "could not import Memory Serves 2.x data" in page.text, path
        assert "data.pk" in page.text, path
        assert "Retry import" in page.text, path
    assert client.get("/media/style.css").status == 200
    assert not (folder / "memoryserves.db").exists()


def test_retry_after_fixing_the_data_switches_to_normal_mode(tmp_path, clients):
    folder = write_corrupt(tmp_path / "data")
    client = clients(folder)
    assert retry(client).status == 303  # still broken: back to the error page
    assert client.state.store is None
    assert "could not import" in client.get("/").text
    write_2x(folder)
    response = retry(client)
    assert (response.status, response.location) == (303, "/")
    assert client.state.store is not None and client.state.import_error is None
    page = client.get("/")
    assert page.status == 200
    assert "Imported 2 memories, 1 glossaries, 5 records and 3 users" in page.text
    client.login("admin", PASSWORDS["admin"])
    assert client.state.store.get_user_by_name("admin").password_hash.startswith("scrypt$")


def test_retry_is_only_offered_on_the_server_computer(tmp_path, clients):
    """In import-failed mode there are no users, so the server computer stands in for an admin."""
    client = clients(write_corrupt(tmp_path / "data"))
    token = client.get("/").csrf_token()  # a valid session token, taken on the server computer
    assert token
    client.remote_addr = "192.168.0.9"
    page = client.get("/")
    assert "Retry import" not in page.text
    assert "on the computer that runs Memory Serves" in page.text
    write_2x(client.state.data_folder)
    response = client.post("/admin/importlegacy", {"csrf_token": token})
    assert response.status == 403
    assert REFUSED_REMOTE in response.text
    assert client.state.store is None
    assert not (client.state.data_folder / "memoryserves.db").exists()


REFUSED_REMOTE = "Only an admin, or a browser on the computer that runs Memory Serves, can import 2.x data."


def test_remote_import_into_an_empty_server_needs_a_site_admin(tmp_path, clients):
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    token = client.get("/users/welcome").csrf_token()
    assert token
    write_2x(folder)
    client.remote_addr = "192.168.0.9"
    old = client.state.store
    response = client.post("/admin/importlegacy", {"csrf_token": token})
    assert response.status == 403
    assert REFUSED_REMOTE in response.text
    assert client.state.store is old
    assert old.list_memories() == [] and old.list_users() == []


def test_admin_import_refuses_a_server_with_data(tmp_path, clients):
    from memoryserves import auth

    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    store = client.state.store
    store.create_user("admin", "admin", auth.hash_password("pw"))
    store.create_memory({"name": "mine", "memtype": "m"})
    write_2x(folder)
    client.login("admin", "pw")
    assert "Import 2.x data" not in client.get("/admin/").text
    response = retry(client)
    assert response.status == 303
    assert "Import is only possible into an empty server." in client.get(response.location).text
    assert client.state.store is store
    assert [m.name for m in store.list_memories()] == ["mine"]
    assert not (folder / "memoryserves-import.db").exists()


def test_admin_import_into_an_empty_server(tmp_path, clients):
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    page = client.get("/users/welcome")
    assert "/admin/importlegacy" in page.text
    assert "Import 2.x data" in client.get("/admin/importlegacy").text
    write_2x(folder)
    old = client.state.store
    response = retry(client)
    assert (response.status, response.location) == (303, "/")
    assert client.state.store is not old
    assert len(client.state.store.list_memories()) == 3
    assert "Imported 2 memories, 1 glossaries, 5 records and 3 users" in client.get("/").text
    assert not [p.name for p in folder.iterdir() if "import" in p.name]  # no temporary files left


def test_admin_import_without_2x_data_says_so(tmp_path, clients):
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    response = retry(client)
    assert f"No Memory Serves 2.x data found in {folder}." in client.get(response.location).text


def test_admin_import_page_is_post_only(tmp_path, clients):
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    write_2x(folder)
    client.get("/admin/importlegacy", {"go": "1"})
    assert client.state.store.list_memories() == []


# ---------------------------------------------------------------------------- API in import-failed mode (C5)


def test_api_guard_in_import_failed_mode(tmp_path):
    """The app-level check step 07's ``/api/v1`` turns on (``tools.ms_import_failed``)."""
    import json

    import cherrypy

    from memoryserves import app
    from tests.conftest import AppClient

    class V1:
        @cherrypy.expose
        def info(self):
            return b'{"api_version": 1}'

        @cherrypy.expose
        def memories(self):
            return b'{"memories": []}'

    state = app.AppState(store=None, data_folder=tmp_path, import_error="broken")
    app.install_tools()
    tree = cherrypy._cptree.Tree()
    tree.mount(V1(), "/api/v1", config={"/": {"tools.ms_import_failed.on": True, "tools.ms_import_failed.state": state}})
    client = AppClient(state, tree)
    assert client.get("/api/v1/info").status == 200
    for method, path in (("GET", "/api/v1/memories"), ("POST", "/api/v1/info"), ("GET", "/api/v1/nope")):
        response = client.request(method, path)
        assert response.status == 500, path
        assert response.header("Content-Type").startswith("application/json")
        assert json.loads(response.body) == {"error": {"code": "internal", "message": app.IMPORT_FAILED_MESSAGE}}
    assert app.IMPORT_FAILED_MESSAGE == "Memory Serves could not import Memory Serves 2.x data. See the server log."
    state.store = object()  # any store: the guard steps aside
    assert client.get("/api/v1/memories").status == 200


def api_call(client, method, path, body=None, token=None):
    import json

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = json.dumps(body).encode("utf-8") if body is not None else b""
    response = client.request(method, path, headers=headers, json_body=data)
    response.json = json.loads(response.body) if response.body else None
    return response


IMPORT_FAILED_BODY = {"error": {"code": "internal", "message": "Memory Serves could not import Memory Serves 2.x data. See the server log."}}


def test_api_in_import_failed_mode_over_http(tmp_path, clients):
    """C5/C8 on the real /api mount: every /api/v1 path but GET (or HEAD) /info is a JSON 500,
    unknown paths and wrong methods included (the check runs before routing)."""
    from memoryserves import api_v1, app

    assert api_v1.IMPORT_FAILED == app.IMPORT_FAILED_MESSAGE
    client = clients(write_corrupt(tmp_path / "data"))
    assert "/api" in client.tree.apps
    assert api_call(client, "GET", "/api/v1/info").status == 200
    assert client.request("HEAD", "/api/v1/info").status == 200
    for method, path in (("GET", "/api/v1/memories"), ("POST", "/api/v1/login"), ("POST", "/api/v1/info"),
                         ("GET", "/api/v1/nope"), ("DELETE", "/api/v1/memories/1")):  # fmt: skip
        response = api_call(client, method, path, {} if method == "POST" else None)
        assert response.status == 500, (method, path)
        assert response.header("Content-Type").startswith("application/json"), path
        assert response.json == IMPORT_FAILED_BODY, path
    assert client.get("/").status == 503  # the web pages keep their own page


def test_api_follows_the_store_swapped_in_by_a_retry(tmp_path, clients):
    """import-failed -> Retry import (web) -> the API serves the imported store, no restart."""
    client = clients(write_corrupt(tmp_path / "data"))
    assert api_call(client, "GET", "/api/v1/memories").status == 500
    write_2x(client.state.data_folder)
    assert retry(client).status == 303
    login = api_call(client, "POST", "/api/v1/login", {"username": "admin", "password": PASSWORDS["admin"]})
    assert login.status == 200, login.json
    token = login.json["token"]
    memories = api_call(client, "GET", "/api/v1/memories", token=token)
    assert memories.status == 200
    assert sorted(m["name"] for m in memories.json["memories"]) == ["Byte name", "Glossary", "日本語 TM"]
    record = api_call(client, "GET", "/api/v1/memories/1/records/1", token=token)
    assert (record.status, record.json["source"]) == (200, "日本語のテキスト")


def test_api_follows_the_store_swapped_in_by_an_admin_import(tmp_path, clients):
    """A running empty store replaced by the import: tokens and data come from the new store."""
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    assert api_call(client, "GET", "/api/v1/info").status == 200
    write_2x(folder)
    assert retry(client).status == 303
    assert api_call(client, "POST", "/api/v1/login", {"username": "admin", "password": PASSWORDS["admin"]}).status == 200
    token = api_call(client, "POST", "/api/v1/login", {"username": "admin", "password": PASSWORDS["admin"]}).json["token"]
    response = api_call(client, "GET", "/api/v1/memories", token=token)
    assert (response.status, len(response.json["memories"])) == (200, 3)


# ---------------------------------------------------------------------------- CLI import-legacy


def test_cli_imports_and_prints_the_banner(tmp_path, capsys, opened):
    from memoryserves import cli

    folder = write_2x(tmp_path / "data")
    assert cli.main(["import-legacy", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "Imported 2 memories, 1 glossaries, 5 records and 3 users from Memory Serves 2.x on " in out
    assert len(opened(folder / "memoryserves.db").list_memories()) == 3


def test_cli_db_option(tmp_path, opened):
    from memoryserves import cli

    folder = write_2x(tmp_path / "data")
    target = tmp_path / "elsewhere" / "new.db"
    target.parent.mkdir()
    assert cli.main(["import-legacy", str(folder), "--db", str(target)]) == 0
    assert not (folder / "memoryserves.db").exists()
    assert len(opened(target).list_users()) == 3


def test_cli_db_option_creates_the_missing_parent_folders(tmp_path, opened):
    from memoryserves import cli

    folder = write_2x(tmp_path / "data")
    target = tmp_path / "not" / "yet" / "there" / "new.db"
    assert cli.main(["import-legacy", str(folder), "--db", str(target)]) == 0
    assert len(opened(target).list_users()) == 3


def test_cli_without_2x_data_exits_2(tmp_path, capsys):
    from memoryserves import cli

    assert cli.main(["import-legacy", str(tmp_path)]) == 2
    assert f"No Memory Serves 2.x data found in {tmp_path}." in capsys.readouterr().out
    assert not (tmp_path / "memoryserves.db").exists()


def test_cli_failure_exits_1(tmp_path, capsys):
    from memoryserves import cli

    folder = write_corrupt(tmp_path / "data")
    assert cli.main(["import-legacy", str(folder)]) == 1
    assert "data.pk" in capsys.readouterr().err
    assert not (folder / "memoryserves.db").exists()


def test_cli_refuses_an_existing_target(tmp_path, capsys):
    from memoryserves import cli

    folder = write_2x(tmp_path / "data")
    (folder / "memoryserves.db").write_bytes(b"mine")
    assert cli.main(["import-legacy", str(folder)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert (folder / "memoryserves.db").read_bytes() == b"mine"


def test_reset_admin_after_a_failed_import_says_why(tmp_path, monkeypatch, capsys):
    """``reset-admin`` runs the first-start import too; a failure is a message, not a traceback."""
    from memoryserves import cli

    folder = write_corrupt(tmp_path / "data")
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "pw")
    assert cli.main(["reset-admin", "--data-folder", str(folder)]) == 1
    assert "could not import" in capsys.readouterr().err.lower()
    assert not (folder / "memoryserves.db").exists()


# ---------------------------------------------------------------------------- review round 1


def test_a_cyclic_prefs_pickle_is_an_import_error(tmp_path):
    """A self-containing list (protocol 0) must not escape as RecursionError and stop the server."""
    folder = write_2x(tmp_path / "data", prefs_values=False)
    (folder / "prefs.pickle").write_bytes(b"(lp0\ng0\na.")
    with pytest.raises(LegacyImportError):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert not (folder / "memoryserves.db").exists()


def test_a_stale_importing_file_that_cant_be_removed_is_an_import_error(tmp_path):
    folder = write_2x(tmp_path / "data")
    (folder / "memoryserves.db.importing").mkdir()  # can't be unlinked, like a locked file
    with pytest.raises(LegacyImportError, match="importing"):
        legacy_import.run(folder, folder / "memoryserves.db")
    assert not (folder / "memoryserves.db").exists()


def test_a_failed_swap_keeps_the_empty_store_working(tmp_path, clients, monkeypatch):
    from memoryserves import app

    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    write_2x(folder)

    real_replace = os.replace

    def locked(src, dst):
        if str(dst).endswith("memoryserves.db"):  # only the swap; the import's own rename works
            raise PermissionError("the store file is in use")
        real_replace(src, dst)

    monkeypatch.setattr(app.os, "replace", locked)
    response = retry(client)
    assert (response.status, response.location) == (303, "/")
    assert "the store file is in use" in client.get("/users/welcome").text
    assert client.state.store.list_memories() == []  # open and attached
    assert (folder / "memoryserves.db").exists()
    assert not [p.name for p in folder.iterdir() if "import" in p.name]


@pytest.mark.parametrize("host,status", [("evil.example:8765", 400), ("evil.example", 400), ("10.0.0.7:8765", 403)])
def test_loopback_trust_needs_a_local_host_header(tmp_path, clients, host, status):
    """DNS rebinding: a page from another site, resolved to 127.0.0.1, sends its own Host name.
    A foreign name is refused by the server-wide Host check (400, ``app.HostRefused``); an IP
    address passes that, and the import's loopback trust still refuses it (403)."""
    client = clients(write_corrupt(tmp_path / "data"))
    token = client.get("/").csrf_token()
    write_2x(client.state.data_folder)
    response = client.post("/admin/importlegacy", {"csrf_token": token}, headers={"Host": host})
    assert response.status == status
    assert client.state.store is None


@pytest.mark.parametrize("host", ["localhost:8765", "127.0.0.1", "[::1]:8765", "ms-server:8765"])
def test_loopback_trust_accepts_local_and_configured_host_names(tmp_path, clients, host):
    client = clients(write_corrupt(tmp_path / "data"))
    client.state.host = "ms-server"
    token = client.get("/").csrf_token()
    write_2x(client.state.data_folder)
    response = client.post("/admin/importlegacy", {"csrf_token": token}, headers={"Host": host})
    assert response.status == 303
    assert client.state.store is not None


SUMMARY = "Repairs made by the 2.x import:"


def test_the_import_log_has_one_summary_of_the_repairs(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b", last_modified=T3), record(2, 1, "a", "b", last_modified=T1),
                      record(3, 1, "", "d"), record(0, 1, "e", "f"))  # fmt: skip
    data[b"memories"][7] = memory(7, "", "x", [])
    _report, store, _records = imported_records(tmp_path, opened, data)
    summaries = [e.message for e in store.list_log() if e.message.startswith(SUMMARY)]
    assert summaries == [
        (f"{SUMMARY} 1 record without a source or translation skipped, 1 record with a repeated key skipped, "
         "0 records without a memory skipped, 1 record id replaced, 1 memory renamed, 1 memory type changed, 0 users skipped, 1 user role changed.")
    ]
    assert sum("has the same key" in e.message for e in store.list_log()) == 1  # per-item entries stay


def test_an_import_without_repairs_still_logs_the_summary(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b"))
    data[b"users"] = {1: data[b"users"][1]}
    _report, store, _records = imported_records(tmp_path, opened, data)
    summaries = [e.message for e in store.list_log() if e.message.startswith(SUMMARY)]
    assert summaries == [f"{SUMMARY} none were needed."]


def test_admin_import_logs_the_banner_once(tmp_path, clients):
    folder = tmp_path / "data"
    client = clients(folder.mkdir() or folder)
    write_2x(folder)
    retry(client)
    banner = client.state.store.get_setting("legacy_import_report")
    text = legacy_import.banner(banner)
    assert sum(e.message.startswith(text) for e in client.state.store.list_log()) == 1


def cp932_prefs_folder(tmp_path):
    """2.x on Japanese Windows: ``data_folder`` a byte string in the ANSI code page (cp932)."""
    elsewhere = write_2x(tmp_path / "データ", prefs_values=False)
    default = tmp_path / "default"
    default.mkdir()
    raw = str(elsewhere).encode("cp932")
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")
    (default / "prefs.pickle").write_bytes(dumps0(prefs(data_folder=raw), text_mode=True))
    return default, elsewhere


def test_a_byte_string_data_folder_is_decoded_with_the_ansi_code_page(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_import, "PATH_ENCODING", "cp932")  # "mbcs" on a Japanese Windows
    default, elsewhere = cp932_prefs_folder(tmp_path)
    assert legacy_import.read_prefs(default)["data_folder"] == str(elsewhere)
    report = legacy_import.run(default, default / "memoryserves.db")
    assert (report.source, report.records) == ("data.pk", 5)


def test_a_data_folder_the_code_page_cannot_decode_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_import, "PATH_ENCODING", "ascii")
    default, elsewhere = cp932_prefs_folder(tmp_path)
    assert legacy_import.read_prefs(default)["data_folder"] == str(elsewhere).encode("cp932").decode("latin-1")


def test_a_data_folder_without_the_code_page_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_import, "PATH_ENCODING", "no-such-codec")
    default, elsewhere = cp932_prefs_folder(tmp_path)
    assert legacy_import.read_prefs(default)["data_folder"] == str(elsewhere).encode("cp932").decode("latin-1")


def test_other_prefs_strings_are_not_decoded_with_the_code_page(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy_import, "PATH_ENCODING", "cp932")
    folder = tmp_path / "default"
    folder.mkdir()
    (folder / "prefs.pickle").write_bytes(dumps0(prefs(note="データ".encode("cp932")), text_mode=True))
    assert legacy_import.read_prefs(folder)["note"] == "データ".encode("cp932").decode("latin-1")


# ---------------------------------------------------------------------------- 2.x next_id (C2 clarification)


def with_next_id(next_id, *records):
    data = one_memory(*records)
    data[b"next_id"] = next_id
    return data


def test_new_record_ids_continue_from_the_2x_next_id(tmp_path, opened):
    """2.x never reused a record id below ``next_id``, even of a deleted record; nor does the import."""
    _report, store, records = imported_records(tmp_path, opened, with_next_id(50, record(3, 1, "a", "b")))
    assert sorted(records) == [3]
    rec, created = store.upsert_record(1, {"source": "new", "trans": "neu"})
    assert created and rec.id == 50


def test_new_record_ids_follow_the_highest_id_above_next_id(tmp_path, opened):
    _report, store, _records = imported_records(tmp_path, opened, with_next_id(2, record(8, 1, "a", "b")))
    assert store.upsert_record(1, {"source": "new", "trans": "neu"})[0].id == 9


def test_replaced_record_ids_start_at_the_2x_next_id(tmp_path, opened):
    data = with_next_id(20, record(0, 1, "a", "b"), record(4, 1, "c", "d"))
    _report, store, records = imported_records(tmp_path, opened, data)
    assert {r.source: i for i, r in records.items()} == {"c": 4, "a": 20}
    assert store.upsert_record(1, {"source": "new", "trans": "neu"})[0].id == 21


def test_an_unreadable_next_id_is_ignored(tmp_path, opened):
    _report, store, _records = imported_records(tmp_path, opened, with_next_id("x", record(3, 1, "a", "b")))
    assert store.upsert_record(1, {"source": "new", "trans": "neu"})[0].id == 4


# ---------------------------------------------------------------------------- where 2.x kept its data (first start)


def test_2x_folders_mirror_loc_get_local_app_data_folder():
    """2.x: ``%ProgramData%\\MemoryServes`` if that is a folder, else ``%LOCALAPPDATA%\\MemoryServes``
    of the user running it; ``data`` below. Both are searched, ProgramData first."""
    from memoryserves import app

    env = {"ProgramData": r"D:\PD", "LOCALAPPDATA": r"D:\Users\taro\AppData\Local"}
    assert app.legacy_2x_folders(env) == [
        Path(r"D:\PD") / "MemoryServes" / "data", Path(r"D:\Users\taro\AppData\Local") / "MemoryServes" / "data",
    ]  # fmt: skip
    assert app.legacy_2x_folders({"LOCALAPPDATA": r"D:\L"}) == [Path(r"D:\L") / "MemoryServes" / "data"]
    assert app.legacy_2x_folders({}) == []


def test_tests_never_search_the_real_2x_folders():
    from memoryserves import app

    assert app.legacy_2x_folders() == []  # the autouse fixture in conftest.py


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The 3.0 data folder (empty) and stand-ins for the two 2.x folders."""
    from memoryserves import app

    data = tmp_path / "ProgramData" / "MemoryServes" / "data"
    program_data = tmp_path / "pd-2x" / "MemoryServes" / "data"
    local = tmp_path / "local-2x" / "MemoryServes" / "data"
    monkeypatch.setattr(app, "legacy_2x_folders", lambda env=None: [program_data, local])
    data.mkdir(parents=True)
    return data, program_data, local


def test_first_start_imports_from_localappdata_when_programdata_has_no_2x_data(places, opened):
    from memoryserves import app

    data, program_data, local = places
    program_data.mkdir(parents=True)  # 2.x made it, or 3.0 did: no 2.x data in it either way
    write_2x(local)
    before = digests(local)
    report = app.run_legacy_import_if_needed(data, data / app.STORE_NAME)
    assert (report.source, report.records) == ("data.pk", 5)
    store = opened(data / app.STORE_NAME)
    assert store.get_setting("data_folder") == str(data)
    assert any(str(local / "data.pk") in e.message for e in store.list_log())
    assert digests(local) == before
    assert not (local / app.STORE_NAME).exists()


def test_first_start_prefers_programdata(places, opened):
    from memoryserves import app

    data, program_data, local = places
    write_2x(program_data, one_memory(record(1, 1, "pd", "pd")))
    write_2x(local)
    assert app.run_legacy_import_if_needed(data, data / app.STORE_NAME).records == 1


def test_first_start_prefers_2x_data_in_the_data_folder_itself(places):
    from memoryserves import app

    data, program_data, _local = places
    write_2x(data, one_memory(record(1, 1, "a", "b"), record(2, 1, "c", "d")))
    write_2x(program_data)
    assert app.run_legacy_import_if_needed(data, data / app.STORE_NAME).records == 2


def test_broken_2x_prefs_in_a_2x_folder_fail_the_import(places):
    from memoryserves import app

    data, program_data, local = places
    program_data.mkdir(parents=True)
    (program_data / "prefs.pickle").write_bytes(b"garbage")
    write_2x(local)
    with pytest.raises(legacy_import.LegacyImportError):
        app.run_legacy_import_if_needed(data, data / app.STORE_NAME)


def test_first_start_without_2x_data_anywhere(places):
    from memoryserves import app

    data, program_data, _local = places
    program_data.mkdir(parents=True)
    store, error = app.open_store(data, data / app.STORE_NAME)
    try:
        assert error is None and store.list_memories() == []
    finally:
        store.close()


def test_admin_import_searches_the_2x_folders_too(places, clients):
    data, _program_data, local = places
    client = clients(data)
    write_2x(local)
    retry(client)
    assert len(client.state.store.list_memories()) == 3


def test_admin_import_names_every_folder_it_searched(places, clients):
    data, program_data, local = places
    client = clients(data)
    response = retry(client)
    assert f"No Memory Serves 2.x data found in {data}, {program_data} or {local}." in client.get(response.location).text


def test_data_db_records_without_a_memory_are_counted_and_logged(tmp_path, opened):
    folder = committed("v2-data-db", tmp_path)
    legacy_import.run(folder, tmp_path / "memoryserves.db")
    messages = [e.message for e in opened(tmp_path / "memoryserves.db").list_log()]
    assert "record 10 names memory 99, which doesn't exist; skipped" in messages
    summary = next(m for m in messages if m.startswith(SUMMARY))
    assert "1 record without a memory skipped" in summary


@pytest.mark.parametrize("header", ["", "  ", ":8765", "[]:8765"])
def test_an_empty_host_name_is_not_local(header):
    from memoryserves.web import import_failed

    assert not import_failed.is_local_host(import_failed.host_name(header), "")
    assert not import_failed.is_local_host(import_failed.host_name(header), "127.0.0.1")


def test_loopback_trust_refuses_an_empty_host_header(tmp_path, clients):
    client = clients(write_corrupt(tmp_path / "data"))
    client.state.host = ""
    token = client.get("/").csrf_token()
    write_2x(client.state.data_folder)
    response = client.post("/admin/importlegacy", {"csrf_token": token}, headers={"Host": ""})
    assert response.status == 400  # the server-wide Host check refuses an empty name first
    assert client.state.store is None


@pytest.mark.parametrize("value", [
    "0001-01-01T00:00:00+09:00", "9999-12-31T23:59:59-09:00",
    datetime.datetime(1, 1, 1, tzinfo=datetime.timezone(datetime.timedelta(hours=9))),
    datetime.datetime(9999, 12, 31, 23, 59, 59, tzinfo=datetime.timezone(datetime.timedelta(hours=-9))),
])  # fmt: skip
def test_times_outside_the_utc_range_are_left_empty(value, caplog):
    with caplog.at_level("WARNING"):
        assert legacy_import.legacy_time(value) is None
    assert "left empty" in caplog.text


@pytest.mark.parametrize("value", ["0001/01/01 00:00:00", datetime.datetime(1, 1, 1), "9999/12/31 23:59:59"])
def test_naive_extreme_times_never_fail(value):
    """In a zone east (or west) of UTC these leave the datetime range; either way no exception."""
    when = legacy_import.legacy_time(value)
    assert when is None or when.tzinfo is not None


def test_a_record_with_an_out_of_range_time_still_imports(tmp_path, opened):
    data = one_memory(record(1, 1, "a", "b", date_created="0001-01-01T00:00:00+09:00"))
    _, _, records = imported_records(tmp_path, opened, data)
    assert records[1].date_created is None


# ---------------------------------------------------------------------------- anon with site_admin (review finding 2)

ANON_ADMIN_WARNING = "gave anonymous visitors (the anon role) the site_admin privilege"


def anon_admin_prefs():
    keys = ["site_admin", "tm_create", "tm_read", "tm_update", "tm_delete", "rec_create", "rec_read", "rec_update", "rec_delete"]
    return prefs(user_privs={r.encode(): k({p: True for p in keys}) for r in ("admin", "user", "guest", "anon")})


def test_the_import_keeps_anon_site_admin_and_the_summary_warns(tmp_path, opened):
    """2.1.3 granted every role every privilege; the import keeps that, and says so."""
    from memoryserves import app

    folder = write_2x(tmp_path / "data", prefs_values=anon_admin_prefs())
    report = app.run_legacy_import_if_needed(folder, folder / "memoryserves.db")
    assert opened(folder / "memoryserves.db").get_setting("privileges")["anon"]["site_admin"] is True
    assert ANON_ADMIN_WARNING in report.banner()
    assert "Permissions" in report.banner()


def test_the_summary_has_no_warning_when_anon_is_not_an_admin(tmp_path):
    from memoryserves import app

    folder = write_2x(tmp_path / "data")
    report = app.run_legacy_import_if_needed(folder, folder / "memoryserves.db")
    assert ANON_ADMIN_WARNING not in report.banner()


def test_the_home_page_import_banner_warns_about_anon_site_admin(tmp_path, clients):
    client = clients(write_2x(tmp_path / "data", prefs_values=anon_admin_prefs()))
    page = client.get("/")
    assert page.status == 200
    banner = page.text.split('id="legacy-banner">', 1)[1].split("</div>", 1)[0]
    assert ANON_ADMIN_WARNING in banner
