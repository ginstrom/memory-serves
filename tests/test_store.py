"""memoryserves.store.Store (contract C2, design 5.2.2)."""

import os
import sqlite3
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from memoryserves import matching
from memoryserves.model import LogEntry, Memory, Record, User
from memoryserves.store import KeyConflict, NotFound, Store

SRC = Path(__file__).resolve().parents[1] / "src"
TABLES = {"schema_version", "memories", "records", "users", "settings", "log"}


@pytest.fixture
def mem(store):
    return store.create_memory({"name": "Main", "memtype": "m"})


def add(store, memory_id, source, trans, **fields):
    return store.upsert_record(memory_id, {"source": source, "trans": trans, **fields})[0]


def cmp_of(text, *, case=True, width=True, hira=True):
    return matching.normalize(text, case=case, width=width, hira=hira)


# ---------------------------------------------------------------------------- schema


def test_new_file_gets_every_table_and_version_1(store, tmp_path):
    con = sqlite3.connect(tmp_path / "memoryserves.db")
    try:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert TABLES <= names
        assert con.execute("SELECT version FROM schema_version").fetchall() == [(1,)]
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        indexes = {r[0]: r[1] for r in con.execute("SELECT name, sql FROM sqlite_master WHERE type='index'")}
        assert indexes["records_memory"] == "CREATE INDEX records_memory ON records(memory_id)"
        assert indexes["records_key"] == "CREATE INDEX records_key ON records(memory_id, source)"
        memories_sql = con.execute("SELECT sql FROM sqlite_master WHERE name='memories'").fetchone()[0]
        assert "id INTEGER PRIMARY KEY AUTOINCREMENT" in memories_sql
    finally:
        con.close()


def test_every_connection_is_wal_full_with_foreign_keys(store):
    results = []

    def check():
        results.append(store.connection_pragmas())

    threads = [threading.Thread(target=check) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    results.append(store.connection_pragmas())
    assert results == [{"journal_mode": "wal", "synchronous": 2, "foreign_keys": 1}] * 4


def test_reopening_keeps_the_data_and_the_version(tmp_path):
    path = tmp_path / "memoryserves.db"
    first = Store.open(path)
    memory = first.create_memory({"name": "Kept", "memtype": "g"})
    rec = add(first, memory.id, "a", "b")
    first.close()

    second = Store.open(path)
    try:
        assert second.get_memory(memory.id).name == "Kept"
        assert second.get_record(memory.id, rec.id) == rec
    finally:
        second.close()
    con = sqlite3.connect(path)
    assert con.execute("SELECT version FROM schema_version").fetchall() == [(1,)]
    con.close()


def test_open_refuses_another_schema_version(tmp_path):
    path = tmp_path / "memoryserves.db"
    Store.open(path).close()
    con = sqlite3.connect(path)
    con.execute("UPDATE schema_version SET version = 2")
    con.commit()
    con.close()
    with pytest.raises(RuntimeError, match="schema version 2"):
        Store.open(path)


# ---------------------------------------------------------------------------- memories


def test_memory_create_get_list_update_delete(store):
    created = store.create_memory(
        {"name": "Patents", "memtype": "g", "creator": "ryan", "client": "ACME",
         "source_language": "ja", "target_language": "en", "notes": "n"}
    )
    assert isinstance(created, Memory)
    assert created.id >= 1
    assert (created.name, created.memtype, created.creator, created.client) == ("Patents", "g", "ryan", "ACME")
    assert created.created_on is not None and created.created_on.tzinfo == UTC
    assert store.get_memory(created.id) == created
    assert store.list_memories() == [created]

    updated = store.update_memory(created.id, {"name": "Patents 2", "notes": "changed", "modified_by": "sam"})
    assert (updated.name, updated.notes, updated.modified_by) == ("Patents 2", "changed", "sam")
    assert updated.created_on == created.created_on
    assert updated.modified_on is not None
    assert store.get_memory(created.id) == updated

    assert store.delete_memory(created.id) is True
    assert store.get_memory(created.id) is None
    assert store.delete_memory(created.id) is False
    assert store.list_memories() == []


def test_update_memory_missing_raises_not_found(store):
    with pytest.raises(NotFound):
        store.update_memory(42, {"name": "x"})


@pytest.mark.parametrize("fields", [{"name": "x", "memtype": "z"}, {"name": "", "memtype": "m"}, {"memtype": "m"}])
def test_create_memory_rejects_bad_fields(store, fields):
    with pytest.raises(ValueError):
        store.create_memory(fields)
    assert store.list_memories() == []


def test_deleting_a_memory_cascades_to_records_and_drops_its_cache(store, mem):
    a = add(store, mem.id, "a", "b")
    assert len(store.match_entries(mem.id)) == 1
    assert store.delete_memory(mem.id)
    assert store.get_record(mem.id, a.id) is None
    with pytest.raises(NotFound):
        store.match_entries(mem.id)
    # A new memory never sees the old one's cache, even if it gets the same id.
    again = store.create_memory({"name": "Again", "memtype": "m"})
    assert store.match_entries(again.id) == ()
    assert store.list_records(again.id, 0, 10) == []


def test_memory_size_is_the_record_count(store, mem):
    assert store.memory_size(mem.id) == 0
    add(store, mem.id, "a", "b")
    add(store, mem.id, "c", "d")
    assert store.memory_size(mem.id) == 2


# ---------------------------------------------------------------------------- records: upsert


def test_upsert_new_key_creates(store, mem):
    rec, created = store.upsert_record(mem.id, {"source": "s", "trans": "t"})
    assert created is True
    assert isinstance(rec, Record)
    assert (rec.memory_id, rec.source, rec.trans, rec.context) == (mem.id, "s", "t", "")
    assert (rec.reliability, rec.validated, rec.ref_count) == (0, False, 0)
    assert rec.date_created is not None and rec.last_modified is not None
    assert store.get_record(mem.id, rec.id) == rec


def test_upsert_same_key_updates_the_same_record(store, mem):
    first, _ = store.upsert_record(mem.id, {"source": "s", "trans": "t"})
    again, created = store.upsert_record(mem.id, {"source": "s", "trans": "t", "reliability": 7, "context": "c"})
    assert created is False
    assert again.id == first.id
    assert (again.reliability, again.context) == (7, "c")
    assert again.date_created == first.date_created
    assert store.memory_size(mem.id) == 1


def test_upsert_key_is_case_and_space_sensitive(store, mem):
    add(store, mem.id, "Spam", "egg")
    _, created_case = store.upsert_record(mem.id, {"source": "spam", "trans": "egg"})
    _, created_space = store.upsert_record(mem.id, {"source": "spam ", "trans": "egg"})
    assert created_case and created_space
    assert store.memory_size(mem.id) == 3


def test_upsert_one_trans_per_source_updates_by_source(store, mem):
    store.set_setting("one_trans_per_source", True)
    first, _ = store.upsert_record(mem.id, {"source": "s", "trans": "t1"})
    second, created = store.upsert_record(mem.id, {"source": "s", "trans": "t2"})
    assert created is False
    assert second.id == first.id and second.trans == "t2"
    assert store.memory_size(mem.id) == 1


def test_upsert_unknown_memory_raises_not_found(store):
    with pytest.raises(NotFound):
        store.upsert_record(99, {"source": "s", "trans": "t"})


@pytest.mark.parametrize("fields", [{"source": "", "trans": "t"}, {"source": "s", "trans": ""}, {"trans": "t"}])
def test_upsert_invalid_key_raises_value_error(store, mem, fields):
    with pytest.raises(ValueError):
        store.upsert_record(mem.id, fields)
    assert store.memory_size(mem.id) == 0


@pytest.mark.parametrize("reliability", [-1, 10])
def test_reliability_outside_0_9_raises_value_error(store, mem, reliability):
    with pytest.raises(ValueError):
        store.upsert_record(mem.id, {"source": "s", "trans": "t", "reliability": reliability})
    rec = add(store, mem.id, "s", "t")
    with pytest.raises(ValueError):
        store.update_record(mem.id, rec.id, {"reliability": reliability})
    assert store.get_record(mem.id, rec.id).reliability == 0


def test_upsert_ignores_unknown_fields_and_a_given_id(store, mem):
    rec, _ = store.upsert_record(mem.id, {"source": "s", "trans": "t", "id": 999, "memory_id": 5, "spam": 1})
    assert rec.id != 999 and rec.memory_id == mem.id


def test_caller_attribution_is_kept_as_given(store, mem):
    rec = add(store, mem.id, "s", "t", created_by="alice", modified_by="bob")
    assert (rec.created_by, rec.modified_by) == ("alice", "bob")
    plain = add(store, mem.id, "s2", "t2")
    assert (plain.created_by, plain.modified_by) == ("", "")


# ---------------------------------------------------------------------------- records: update, delete, read


def test_update_record_changes_fields(store, mem):
    rec = add(store, mem.id, "s", "t")
    updated = store.update_record(mem.id, rec.id, {"trans": "t2", "validated": True, "ref_count": 3})
    assert (updated.id, updated.trans, updated.validated, updated.ref_count) == (rec.id, "t2", True, 3)
    assert store.get_record(mem.id, rec.id) == updated


def test_update_to_another_records_key_raises_key_conflict_and_changes_nothing(store, mem):
    a = add(store, mem.id, "a", "x")
    b = add(store, mem.id, "b", "y")
    entries_before = tuple(store.match_entries(mem.id))
    with pytest.raises(KeyConflict):
        store.update_record(mem.id, b.id, {"source": "a", "trans": "x", "context": "lost"})
    assert store.get_record(mem.id, a.id) == a
    assert store.get_record(mem.id, b.id) == b
    assert tuple(store.match_entries(mem.id)) == entries_before


def test_update_to_its_own_key_is_not_a_conflict(store, mem):
    a = add(store, mem.id, "a", "x")
    assert store.update_record(mem.id, a.id, {"source": "a", "trans": "x", "context": "c"}).context == "c"


def test_update_conflict_uses_source_alone_in_one_trans_mode(store, mem):
    store.set_setting("one_trans_per_source", True)
    add(store, mem.id, "a", "x")
    b = add(store, mem.id, "b", "y")
    with pytest.raises(KeyConflict):
        store.update_record(mem.id, b.id, {"source": "a"})


def test_update_missing_record_raises_not_found(store, mem):
    with pytest.raises(NotFound):
        store.update_record(mem.id, 12345, {"trans": "x"})
    rec = add(store, mem.id, "s", "t")
    with pytest.raises(NotFound):
        store.update_record(mem.id + 1, rec.id, {"trans": "x"})


@pytest.mark.parametrize("fields", [{"source": ""}, {"trans": ""}])
def test_update_to_an_empty_key_raises_value_error(store, mem, fields):
    rec = add(store, mem.id, "s", "t")
    with pytest.raises(ValueError):
        store.update_record(mem.id, rec.id, fields)


def test_delete_record(store, mem):
    rec = add(store, mem.id, "s", "t")
    assert store.delete_record(mem.id + 1, rec.id) is False
    assert store.delete_record(mem.id, rec.id) is True
    assert store.delete_record(mem.id, rec.id) is False
    assert store.get_record(mem.id, rec.id) is None


def test_get_record_only_within_its_memory(store, mem):
    other = store.create_memory({"name": "Other", "memtype": "m"})
    rec = add(store, mem.id, "s", "t")
    assert store.get_record(other.id, rec.id) is None


def test_list_records_pages_by_id(store, mem):
    recs = [add(store, mem.id, f"s{i}", "t") for i in range(5)]
    assert store.list_records(mem.id, 0, 2) == recs[:2]
    assert store.list_records(mem.id, 2, 2) == recs[2:4]
    assert store.list_records(mem.id, 4, 10) == recs[4:]
    assert store.list_records(mem.id, 10, 10) == []


def test_find_records_applies_the_predicate_in_id_order_up_to_limit(store, mem):
    recs = [add(store, mem.id, f"s{i}", "even" if i % 2 == 0 else "odd") for i in range(7)]
    found = store.find_records(mem.id, lambda r: r.trans == "even", 3)
    assert found == [recs[0], recs[2], recs[4]]
    assert store.find_records(mem.id, lambda r: r.trans == "even", None) == recs[0::2]


def test_find_records_across_all_memories(store, mem):
    other = store.create_memory({"name": "Other", "memtype": "g"})
    a = add(store, mem.id, "x", "1")
    b = add(store, other.id, "x", "2")
    assert store.find_records(None, lambda r: r.source == "x", None) == [a, b]


# ---------------------------------------------------------------------------- key lookup


def test_old_key_is_free_after_an_update(store, mem):
    a = add(store, mem.id, "s", "t1")
    store.update_record(mem.id, a.id, {"trans": "t2"})
    again, created = store.upsert_record(mem.id, {"source": "s", "trans": "t1"})
    assert created and again.id != a.id
    same, created = store.upsert_record(mem.id, {"source": "s", "trans": "t2"})
    assert not created and same.id == a.id


def test_key_is_free_after_a_delete(store, mem):
    a = add(store, mem.id, "s", "t")
    store.delete_record(mem.id, a.id)
    again, created = store.upsert_record(mem.id, {"source": "s", "trans": "t"})
    assert created and again.id > a.id


def test_keys_are_per_memory(store, mem):
    other = store.create_memory({"name": "Other", "memtype": "m"})
    a = add(store, mem.id, "s", "t")
    b, created = store.upsert_record(other.id, {"source": "s", "trans": "t"})
    assert created and b.id != a.id
    store.update_record(other.id, b.id, {"context": "x"})  # no conflict with the other memory


def test_two_stores_on_one_file_never_duplicate_a_key(store, mem, tmp_path):
    second = Store.open(tmp_path / "memoryserves.db")
    try:
        a = add(store, mem.id, "a", "1")
        b = add(second, mem.id, "b", "2")
        again, created = store.upsert_record(mem.id, {"source": "b", "trans": "2"})
        assert not created and again.id == b.id
        again, created = second.upsert_record(mem.id, {"source": "a", "trans": "1"})
        assert not created and again.id == a.id
        assert store.memory_size(mem.id) == 2
        with pytest.raises(KeyConflict):
            store.update_record(mem.id, a.id, {"source": "b", "trans": "2"})
    finally:
        second.close()


def test_key_lookup_uses_the_records_key_index(store, mem):
    con = sqlite3.connect(store._path)
    try:
        plan = con.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM records WHERE memory_id = ? AND source = ? AND trans = ?",
            (mem.id, "s", "t"),
        ).fetchall()
    finally:
        con.close()
    assert any("records_key" in row[-1] for row in plan)


def test_key_lookup_follows_mode_switches(store, mem):
    add(store, mem.id, "s", "t1", last_modified="2020-01-01T00:00:00Z")
    t2 = add(store, mem.id, "s", "t2", last_modified="2021-01-01T00:00:00Z")
    store.set_setting("one_trans_per_source", True)
    kept, created = store.upsert_record(mem.id, {"source": "s", "trans": "t3"})
    assert not created and kept.id == t2.id
    store.set_setting("one_trans_per_source", False)
    _, created = store.upsert_record(mem.id, {"source": "s", "trans": "t4"})
    assert created
    same, created = store.upsert_record(mem.id, {"source": "s", "trans": "t3"})
    assert not created and same.id == t2.id


def test_memory_ids_are_never_reused(store):
    first = store.create_memory({"name": "First", "memtype": "m"})
    add(store, first.id, "a", "b")
    store.delete_memory(first.id)
    second = store.create_memory({"name": "Second", "memtype": "m"})
    assert second.id > first.id  # memories.id is AUTOINCREMENT (maintainer decision 2026-12-02)
    _, created = store.upsert_record(second.id, {"source": "a", "trans": "b"})
    assert created


def test_bulk_load_advances_the_memory_ids_past_the_loaded_ones(store):
    store.bulk_load([{"id": 7, "name": "m", "memtype": "m"}], [], [], {}, [])
    store.delete_memory(7)
    assert store.create_memory({"name": "new", "memtype": "m"}).id > 7


def test_user_ids_are_never_reused(store):
    first = store.create_user("first", "user", "md5$")
    store.delete_user(first.id)
    second = store.create_user("second", "user", "md5$")
    assert second.id > first.id  # users.id is AUTOINCREMENT (maintainer decision 2026-12-02)


def test_user_ids_are_never_reused_after_reopening(tmp_path):
    path = tmp_path / "memoryserves.db"
    opened = Store.open(path)
    first = opened.create_user("first", "user", "md5$")
    opened.delete_user(first.id)
    opened.close()
    reopened = Store.open(path)
    try:
        assert reopened.create_user("second", "user", "md5$").id > first.id
    finally:
        reopened.close()


def test_bulk_load_advances_the_user_ids_past_the_loaded_ones(store):
    store.bulk_load([], [], [{"id": 7, "name": "u", "role": "user", "password_hash": "md5$"}], {}, [])
    store.delete_user(7)
    assert store.create_user("new", "user", "md5$").id > 7


def test_bulk_loaded_keys_are_found(store):
    store.bulk_load([{"id": 1, "name": "m", "memtype": "m"}],
                    [{"id": 5, "memory_id": 1, "source": "a", "trans": "b"}], [], {}, [])
    rec, created = store.upsert_record(1, {"source": "a", "trans": "b"})
    assert not created and rec.id == 5


def test_bulk_load_rejects_duplicate_keys(store):
    with pytest.raises(KeyConflict):
        store.bulk_load([{"id": 1, "name": "m", "memtype": "m"}],
                        [{"id": 5, "memory_id": 1, "source": "a", "trans": "b"},
                         {"id": 6, "memory_id": 1, "source": "a", "trans": "b"}], [], {}, [])
    with pytest.raises(KeyConflict):
        store.bulk_load([{"id": 1, "name": "m", "memtype": "m"}],
                        [{"id": 5, "memory_id": 1, "source": "a", "trans": "b"},
                         {"id": 6, "memory_id": 1, "source": "a", "trans": "c"}], [],
                        {"one_trans_per_source": True}, [])
    assert store.list_memories() == []


# ---------------------------------------------------------------------------- ids


def test_record_ids_are_never_reused(store, mem):
    add(store, mem.id, "a", "1")
    top = add(store, mem.id, "b", "2")
    store.delete_record(mem.id, top.id)
    again = add(store, mem.id, "c", "3")
    assert again.id > top.id


def test_bulk_load_keeps_ids_and_advances_the_sequence(store):
    memories = [Memory(id=7, name="Imported", memtype="m", creator="", created_on=None, client="",
                       source_language="", target_language="", notes="", modified_by="", modified_on=None)]
    when = datetime(2008, 1, 1, tzinfo=UTC)
    records = [
        Record(id=rid, memory_id=7, source=f"s{rid}", trans="t", context="", created_by="", modified_by="",
               date_created=when, last_modified=when, reliability=1, validated=True, ref_count=2)
        for rid in (3, 500)
    ]
    users = [User(id=4, name="admin", role="admin", password_hash="md5$x", ip="")]
    log = [LogEntry(id=1, severity="info", at=when, message="imported", user="")]
    store.bulk_load(memories, records, users, {"normalize_case": False}, log)

    assert store.get_memory(7).name == "Imported"
    assert [r.id for r in store.list_records(7, 0, 10)] == [3, 500]
    assert store.get_record(7, 500) == records[1]
    assert store.get_user(4).name == "admin"
    assert store.get_setting("normalize_case") is False
    assert [e.message for e in store.list_log()] == ["imported"]
    new = add(store, 7, "new", "t")
    assert new.id > 500


def test_bulk_load_accepts_dicts(store):
    store.bulk_load(
        [{"id": 2, "name": "D", "memtype": "g"}],
        [{"id": 9, "memory_id": 2, "source": "a", "trans": "b"}],
        [{"id": 1, "name": "u", "role": "user", "password_hash": "h"}],
        {},
        [],
    )
    assert store.get_record(2, 9).source == "a"
    assert add(store, 2, "c", "d").id == 10


def test_bulk_load_fails_on_a_non_empty_store(store, mem):
    with pytest.raises(RuntimeError, match="empty"):
        store.bulk_load([], [], [], {}, [])


@pytest.mark.parametrize("table", ["users", "settings", "log"])
def test_bulk_load_fails_if_any_table_has_rows(store, table):
    if table == "users":
        store.create_user("u", "user", "h")
    elif table == "settings":
        store.set_setting("data_folder", "x")
    else:
        store.add_log("info", "hello")
    with pytest.raises(RuntimeError, match="empty"):
        store.bulk_load([{"id": 1, "name": "m", "memtype": "m"}], [], [], {}, [])
    assert store.get_memory(1) is None


def test_bulk_load_is_one_transaction(store):
    with pytest.raises(ValueError):
        store.bulk_load(
            [{"id": 1, "name": "m", "memtype": "m"}],
            [{"id": 1, "memory_id": 1, "source": "ok", "trans": "ok"},
             {"id": 2, "memory_id": 1, "source": "", "trans": "bad"}],
            [], {}, [],
        )
    assert store.list_memories() == []


# ---------------------------------------------------------------------------- one translation per source


def test_switching_to_one_trans_keeps_the_most_recently_modified_per_source(store, mem):
    other = store.create_memory({"name": "Other", "memtype": "m"})
    old = add(store, mem.id, "s", "old", last_modified="2020-01-01T00:00:00Z")
    new = add(store, mem.id, "s", "new", last_modified="2021-01-01T00:00:00Z")
    older = add(store, mem.id, "s", "older", last_modified="2019-01-01T00:00:00Z")
    single = add(store, mem.id, "single", "x")
    # Same source in another memory is a different key.
    elsewhere = add(store, other.id, "s", "elsewhere", last_modified="2018-01-01T00:00:00Z")
    store.match_entries(mem.id)  # build the cache first, so the switch has to update it

    store.set_setting("one_trans_per_source", True)

    assert store.get_setting("one_trans_per_source") is True
    assert [r.id for r in store.list_records(mem.id, 0, 10)] == sorted([new.id, single.id])
    assert store.get_record(mem.id, old.id) is None and store.get_record(mem.id, older.id) is None
    assert store.get_record(other.id, elsewhere.id) == elsewhere
    assert sorted(e[0] for e in store.match_entries(mem.id)) == sorted([new.id, single.id])


def test_one_trans_tie_break_keeps_the_highest_id(store, mem):
    same = "2020-01-01T00:00:00Z"
    add(store, mem.id, "s", "a", last_modified=same)
    b = add(store, mem.id, "s", "b", last_modified=same)
    store.set_setting("one_trans_per_source", True)
    assert [r.id for r in store.list_records(mem.id, 0, 10)] == [b.id]


def test_one_trans_record_without_a_time_loses(store, mem, tmp_path):
    dated = add(store, mem.id, "s", "dated", last_modified="2000-01-01T00:00:00Z")
    undated = add(store, mem.id, "s", "undated")
    con = sqlite3.connect(tmp_path / "memoryserves.db")  # imported 2.x data may lack times
    con.execute("UPDATE records SET last_modified = NULL WHERE id = ?", (undated.id,))
    con.commit()
    con.close()
    store.set_setting("one_trans_per_source", True)
    assert [r.id for r in store.list_records(mem.id, 0, 10)] == [dated.id]


def test_switching_one_trans_off_keeps_records(store, mem):
    store.set_setting("one_trans_per_source", True)
    add(store, mem.id, "s", "t")
    store.set_setting("one_trans_per_source", False)
    add(store, mem.id, "s", "t2")
    assert store.memory_size(mem.id) == 2


# ---------------------------------------------------------------------------- match cache


def test_match_entries_are_the_normalized_records(store, mem):
    a = add(store, mem.id, "<b>ＡＢＣ</b> Spam", "ひらがな")
    b = add(store, mem.id, "Egg", "ｶﾀｶﾅ")
    assert list(store.match_entries(mem.id)) == [
        (a.id, cmp_of(a.source), cmp_of(a.trans)),
        (b.id, cmp_of(b.source), cmp_of(b.trans)),
    ]
    assert cmp_of(a.source) == "abc spam"


def test_match_entries_follow_add_update_and_delete(store, mem):
    a = add(store, mem.id, "Alpha", "x")
    assert [e[1] for e in store.match_entries(mem.id)] == ["alpha"]
    b = add(store, mem.id, "Beta", "y")
    store.update_record(mem.id, a.id, {"source": "GAMMA"})
    assert sorted(e[1] for e in store.match_entries(mem.id)) == ["beta", "gamma"]
    store.upsert_record(mem.id, {"source": "Beta", "trans": "y", "context": "c"})
    store.delete_record(mem.id, a.id)
    assert list(store.match_entries(mem.id)) == [(b.id, "beta", "y")]


def test_match_entries_follow_writes_from_the_start(store, mem):
    # The cache is built lazily; a write before the first read must still be visible.
    a = add(store, mem.id, "Alpha", "x")
    store.update_record(mem.id, a.id, {"trans": "Z"})
    assert list(store.match_entries(mem.id)) == [(a.id, "alpha", "z")]


def test_changing_a_normalize_setting_rebuilds_the_cache(store, mem):
    a = add(store, mem.id, "Spam ＡＢ", "かな")
    assert list(store.match_entries(mem.id)) == [(a.id, "spam ab", "カナ")]
    store.set_setting("normalize_case", False)
    assert list(store.match_entries(mem.id)) == [(a.id, "Spam AB", "カナ")]
    store.set_setting("normalize_width", False)
    store.set_setting("normalize_hira", False)
    assert list(store.match_entries(mem.id)) == [(a.id, "Spam ＡＢ", "かな")]


def test_rebuild_match_cache_uses_the_current_settings(store, mem):
    a = add(store, mem.id, "Spam", "x")
    store.match_entries(mem.id)
    store.rebuild_match_cache()
    assert list(store.match_entries(mem.id)) == [(a.id, "spam", "x")]


def test_match_entries_unknown_memory_raises_not_found(store):
    with pytest.raises(NotFound):
        store.match_entries(5)


def test_a_snapshot_is_not_changed_by_later_writes(store, mem):
    add(store, mem.id, "a", "b")
    snapshot = store.match_entries(mem.id)
    add(store, mem.id, "c", "d")
    assert len(snapshot) == 1
    assert len(store.match_entries(mem.id)) == 2


# ---------------------------------------------------------------------------- text that UTF-8 cannot hold


def test_lone_surrogates_round_trip_and_keep_their_key(tmp_path):
    path = tmp_path / "memoryserves.db"
    store = Store.open(path)
    memory = store.create_memory({"name": "Sur\ud800", "memtype": "m"})
    fields = {"source": "a\ud800b", "trans": "x\udfff", "context": "\udc00", "created_by": "\ud83d"}
    rec, created = store.upsert_record(memory.id, fields)
    assert created
    assert (rec.source, rec.trans, rec.context, rec.created_by) == ("a\ud800b", "x\udfff", "\udc00", "\ud83d")
    assert store.get_record(memory.id, rec.id) == rec

    again, created = store.upsert_record(memory.id, {"source": "a\ud800b", "trans": "x\udfff", "reliability": 3})
    assert not created and again.id == rec.id
    # A different, valid string is a different key.
    _, created = store.upsert_record(memory.id, {"source": "a�b", "trans": "x�"})
    assert created
    assert (rec.id, "a\ud800b", "x\udfff") in store.match_entries(memory.id)
    found = store.find_records(memory.id, lambda r: r.source == "a\ud800b", None)
    assert [r.id for r in found] == [rec.id]
    store.close()

    reopened = Store.open(path)
    try:
        assert reopened.get_memory(memory.id).name == "Sur\ud800"
        assert reopened.get_record(memory.id, rec.id).source == "a\ud800b"
        assert reopened.get_record(memory.id, rec.id).reliability == 3
    finally:
        reopened.close()


def test_entities_that_normalize_to_lone_surrogates_stay_in_the_cache(store, mem):
    rec = add(store, mem.id, "&#xD800;x", "a&#xdc00;b")
    assert list(store.match_entries(mem.id)) == [(rec.id, "\ud800x", "a\udc00b")]
    assert store.get_record(mem.id, rec.id).source == "&#xD800;x"


def test_one_trans_collapse_with_surrogate_sources(store, mem):
    add(store, mem.id, "s\ud800", "old", last_modified="2020-01-01T00:00:00Z")
    new = add(store, mem.id, "s\ud800", "new", last_modified="2021-01-01T00:00:00Z")
    plain = add(store, mem.id, "s", "plain")
    store.set_setting("one_trans_per_source", True)
    assert [r.id for r in store.list_records(mem.id, 0, 10)] == [new.id, plain.id]


# ---------------------------------------------------------------------------- times


def test_times_round_trip_as_aware_utc(store, mem):
    when = datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)
    rec = add(store, mem.id, "s", "t", date_created=when, last_modified="2026-11-30T09:00:00Z")
    got = store.get_record(mem.id, rec.id)
    assert got.date_created == when and got.date_created.tzinfo == UTC
    assert got.last_modified == datetime(2026, 11, 30, 9, tzinfo=UTC)
    m = store.update_memory(mem.id, {"created_on": when})
    assert store.get_memory(mem.id).created_on == when == m.created_on


def test_naive_datetimes_raise_value_error(store, mem):
    naive = datetime(2026, 1, 1)
    with pytest.raises(ValueError):
        store.create_memory({"name": "n", "memtype": "m", "created_on": naive})
    with pytest.raises(ValueError):
        store.upsert_record(mem.id, {"source": "s", "trans": "t", "date_created": naive})
    rec = add(store, mem.id, "s", "t")
    with pytest.raises(ValueError):
        store.update_record(mem.id, rec.id, {"last_modified": naive})
    with pytest.raises(ValueError):
        store.update_memory(mem.id, {"modified_on": naive})


def test_stored_times_are_iso_utc_text(store, mem, tmp_path):
    add(store, mem.id, "s", "t", date_created=datetime(2026, 11, 30, 8, tzinfo=UTC))
    con = sqlite3.connect(tmp_path / "memoryserves.db")
    assert con.execute("SELECT date_created FROM records").fetchone() == ("2026-11-30T08:00:00Z",)
    con.close()


def test_omitted_times_are_filled_with_now(store, mem):
    before = datetime.now(UTC).replace(microsecond=0)
    rec = add(store, mem.id, "s", "t")
    after = datetime.now(UTC)
    assert before <= rec.date_created <= after
    assert before <= rec.last_modified <= after
    assert before <= mem.created_on <= after


# ---------------------------------------------------------------------------- users, settings, log


def test_users_crud(store):
    u = store.create_user("alice", "user", "scrypt$x", ip="1.1.1.1")
    assert isinstance(u, User)
    assert (u.name, u.role, u.password_hash, u.ip) == ("alice", "user", "scrypt$x", "1.1.1.1")
    assert store.get_user(u.id) == u
    assert store.get_user_by_name("alice") == u
    assert store.get_user_by_name("bob") is None
    assert store.list_users() == [u]
    changed = store.update_user(u.id, {"role": "admin", "ip": ""})
    assert (changed.role, changed.ip) == ("admin", "")
    assert store.delete_user(u.id) is True
    assert store.delete_user(u.id) is False
    assert store.get_user(u.id) is None


def test_user_errors(store):
    store.create_user("alice", "user", "h")
    with pytest.raises(KeyConflict):
        store.create_user("alice", "guest", "h")
    with pytest.raises(ValueError):
        store.create_user("bob", "emperor", "h")
    with pytest.raises(ValueError):
        store.create_user("", "user", "h")
    with pytest.raises(NotFound):
        store.update_user(99, {"role": "user"})


def test_settings_defaults_and_round_trip(store):
    assert store.get_setting("normalize_case") is True
    assert store.get_setting("normalize_width") is True
    assert store.get_setting("normalize_hira") is True
    assert store.get_setting("one_trans_per_source") is False
    assert store.get_setting("data_folder") is None
    assert store.get_setting("missing", "fallback") == "fallback"
    privileges = {"admin": {"site_admin": True}, "anon": {"rec_read": True}}
    store.set_setting("privileges", privileges)
    assert store.get_setting("privileges") == privileges


def test_settings_reject_values_json_cannot_hold(store):
    with pytest.raises(TypeError):
        store.set_setting("data_folder", object())
    assert store.get_setting("data_folder") is None


def test_log_newest_first_with_limit(store):
    for i in range(5):
        store.add_log("info", f"m{i}", user="u")
    entries = store.list_log(limit=3)
    assert [e.message for e in entries] == ["m4", "m3", "m2"]
    assert all(isinstance(e, LogEntry) and e.user == "u" and e.at.tzinfo == UTC for e in entries)
    store.add_log("error", "boom")
    assert store.list_log(limit=1)[0].severity == "error"
    assert store.list_log(limit=1)[0].user == ""


def test_clear_log_removes_every_entry_and_nothing_else(store, mem):
    """Extra to C2, for the web UI's "Clear Log" (2.x ``Log.clear``)."""
    add(store, mem.id, "a", "b")
    store.set_setting("normalize_case", False)
    for i in range(3):
        store.add_log("info", f"m{i}")
    store.clear_log()
    assert store.list_log() == []
    assert store.memory_size(mem.id) == 1
    assert store.get_setting("normalize_case") is False
    store.add_log("info", "after")
    assert [e.message for e in store.list_log()] == ["after"]


# ---------------------------------------------------------------------------- concurrency


def test_concurrent_upserts_from_8_threads(store, mem):
    errors = []
    start = threading.Barrier(8)

    def work(t):
        try:
            start.wait()
            for i in range(200):
                if i % 2:
                    store.upsert_record(mem.id, {"source": f"thread{t}-{i}", "trans": "t"})
                else:
                    store.upsert_record(mem.id, {"source": f"shared-{i}", "trans": "t", "context": str(t)})
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    records = store.list_records(mem.id, 0, 10_000)
    assert len(records) == 8 * 100 + 100
    assert len({r.id for r in records}) == len(records)
    assert len({(r.source, r.trans) for r in records}) == len(records)
    assert len(store.match_entries(mem.id)) == len(records)


def test_reads_on_other_threads_see_committed_writes(store, mem):
    rec = add(store, mem.id, "s", "t")
    seen = []
    thread = threading.Thread(target=lambda: seen.append(store.get_record(mem.id, rec.id)))
    thread.start()
    thread.join()
    assert seen == [rec]


# ---------------------------------------------------------------------------- durability (A6)

CHILD = """
import sys
from pathlib import Path
from memoryserves.store import Store

store = Store.open(Path(sys.argv[1]))
rec, created = store.upsert_record(int(sys.argv[2]), {"source": sys.argv[3], "trans": "durable"})
print(rec.id, flush=True)
sys.stdin.read()  # block until killed
"""


def test_an_acknowledged_write_survives_a_hard_kill(tmp_path):
    path = tmp_path / "memoryserves.db"
    setup = Store.open(path)
    memory = setup.create_memory({"name": "Durable", "memtype": "m"})
    setup.close()
    env = {**os.environ, "PYTHONPATH": str(SRC)}

    for i in range(20):
        child = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(path), str(memory.id), f"source {i}"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True,
        )
        try:
            line = child.stdout.readline()
            assert line.strip().isdigit(), child.stderr.read()
            rec_id = int(line)
        finally:
            child.kill()  # TerminateProcess on Windows: no cleanup, no close()
            child.wait(timeout=30)
            child.stdin.close()
            child.stdout.close()
            child.stderr.close()

        reopened = Store.open(path)
        try:
            got = reopened.get_record(memory.id, rec_id)
            assert got is not None, f"iteration {i}: record {rec_id} lost"
            assert got.source == f"source {i}"
        finally:
            reopened.close()

    final = Store.open(path)
    assert final.memory_size(memory.id) == 20
    final.close()


# ---------------------------------------------------------------------------- upsert options (step 07)


def test_upsert_without_allow_update_refuses_an_existing_key_and_changes_nothing(store, mem):
    rec = add(store, mem.id, "spam", "egg", reliability=1)
    with pytest.raises(KeyConflict):
        store.upsert_record(mem.id, {"source": "spam", "trans": "egg", "reliability": 9}, allow_update=False)
    assert store.get_record(mem.id, rec.id).reliability == 1
    new, created = store.upsert_record(mem.id, {"source": "ham", "trans": "egg"}, allow_update=False)
    assert created and new.source == "ham"


def test_upsert_new_defaults_apply_only_to_a_new_record(store, mem):
    rec = add(store, mem.id, "spam", "egg", created_by="ryan")
    same, created = store.upsert_record(mem.id, {"source": "spam", "trans": "egg"}, new_defaults={"created_by": "sam"})
    assert not created and same.created_by == "ryan"
    new, created = store.upsert_record(mem.id, {"source": "ham", "trans": "egg"}, new_defaults={"created_by": "sam"})
    assert created and new.created_by == "sam"
    given, _ = store.upsert_record(
        mem.id, {"source": "jam", "trans": "egg", "created_by": "kim"}, new_defaults={"created_by": "sam"}
    )
    assert given.created_by == "kim" and rec.id != new.id
