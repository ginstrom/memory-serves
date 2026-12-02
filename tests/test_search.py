"""memoryserves.search on a store: behaviour the ported 2.x tests don't pin down."""

from datetime import UTC, datetime

import pytest

from memoryserves import search
from memoryserves.store import Store


def test_search_uses_the_stores_normalize_settings(store):
    mem = store.create_memory({"name": "m", "memtype": "m"})
    rec, _ = store.upsert_record(mem.id, {"source": "Spam ＡＢ", "trans": "かな"})
    assert search.search_records(store, mem.id, ["source:spam ab"]) == [rec]
    assert search.search_records(store, mem.id, ["trans:カナ"]) == [rec]
    store.set_setting("normalize_case", False)
    assert search.search_records(store, mem.id, ["source:spam"]) == []
    assert search.search_records(store, mem.id, ["source:Spam AB"]) == [rec]
    store.set_setting("normalize_hira", False)
    assert search.search_records(store, mem.id, ["trans:カナ"]) == []


def test_search_no_filters_is_every_record_by_id(store):
    mem = store.create_memory({"name": "m", "memtype": "m"})
    other = store.create_memory({"name": "o", "memtype": "g"})
    a, _ = store.upsert_record(mem.id, {"source": "a", "trans": "1"})
    b, _ = store.upsert_record(other.id, {"source": "b", "trans": "2"})
    assert search.search_records(store, mem.id, []) == [a]
    assert search.search_records(store, None, []) == [a, b]


def test_date_filters_skip_records_without_a_time(store, tmp_path):
    import sqlite3

    mem = store.create_memory({"name": "m", "memtype": "m"})
    dated, _ = store.upsert_record(mem.id, {"source": "a", "trans": "1", "date_created": datetime(2000, 1, 1, tzinfo=UTC)})
    undated, _ = store.upsert_record(mem.id, {"source": "b", "trans": "2"})
    con = sqlite3.connect(tmp_path / "memoryserves.db")
    con.execute("UPDATE records SET date_created = NULL, last_modified = NULL WHERE id = ?", (undated.id,))
    con.commit()
    con.close()
    assert search.search_records(store, mem.id, ["created-before:2001-01-01"]) == [dated]
    assert [r.id for r in search.search_records(store, mem.id, ["created-after:1999-01-01"])] == [dated.id]
    assert search.search_records(store, mem.id, ["modified-before:2100-01-01"]) == [store.get_record(mem.id, dated.id)]


def test_term_to_date_is_midnight_utc():
    assert search.term_to_date("2000-10-1") == datetime(2000, 10, 1, tzinfo=UTC)


def test_do_replacement_does_not_change_the_found_record(store):
    mem = store.create_memory({"name": "m", "memtype": "m"})
    rec, _ = store.upsert_record(mem.id, {"source": "foo", "trans": "bar"})
    result = search.do_replacement({"found": rec, "replacefrom": "foo", "replaceto": "baz"})
    assert (rec.source, result.source, result.id) == ("foo", "baz", rec.id)
    assert store.get_record(mem.id, rec.id) == rec


def test_replace_over_a_duplicate_is_one_transaction(store, monkeypatch):
    mem = store.create_memory({"name": "m", "memtype": "m"})
    found, _ = store.upsert_record(mem.id, {"source": "foo", "trans": "x"})
    dup, _ = store.upsert_record(mem.id, {"source": "baz", "trans": "x"})

    def crash(*args, **kwargs):
        raise RuntimeError("crash")

    monkeypatch.setattr(Store, "_set_record", crash)
    with pytest.raises(RuntimeError):
        search.replace_record(store, mem.id, found.id, "foo", "baz")
    monkeypatch.undo()
    assert store.get_record(mem.id, dup.id) == dup
    assert store.get_record(mem.id, found.id) == found


def test_replace_over_a_duplicate_replaces_it(store):
    mem = store.create_memory({"name": "m", "memtype": "m"})
    found, _ = store.upsert_record(mem.id, {"source": "foo", "trans": "x"})
    dup, _ = store.upsert_record(mem.id, {"source": "baz", "trans": "x"})
    stored, duplicate = search.replace_record(store, mem.id, found.id, "foo", "baz")
    assert duplicate and stored.id == found.id and stored.source == "baz"
    assert store.get_record(mem.id, dup.id) is None
    assert [e[0] for e in store.match_entries(mem.id)] == [found.id]
