"""Store-level behaviour of the 2.x pickle-API tests that step 01 deleted from ``test_api.py``.

Each test names the 2.x test (``legacy/MemoryServes/test/test_api.py``) whose add, update,
delete or lookup behaviour it keeps. Two 2.x behaviours change on purpose (contracts C2 and C5):

- updating a record id that doesn't exist raised nothing and added a record; it now raises
  ``NotFound`` (the API answers 404);
- updating a record to another record's key merged the two; it now raises ``KeyConflict`` (409).

Search, concordance, gloss and login behaviour of those tests belongs to steps 07 and 04.
"""

from datetime import UTC, datetime

import pytest

from memoryserves.store import KeyConflict, NotFound


@pytest.fixture
def mem(store):
    return store.create_memory({"name": "ApiTester", "memtype": "m"})


def add(store, memory_id, **fields):
    return store.upsert_record(memory_id, fields)[0]


# ---------------------------------------------------------------------------- memories


def test_add_mem_create(store, mem):
    """TestAddMem.test_create"""
    created = store.create_memory({"name": "TestAddMem.test_create", "memtype": "m", "creator": "Ryan"})
    assert (created.name, created.creator) == ("TestAddMem.test_create", "Ryan")
    assert created.id == mem.id + 1


def test_del_mem_delete_and_doesnt_exist(store, mem):
    """TestDelMem.test_delete, TestDelMem.test_doesnt_exist"""
    assert store.delete_memory(4) is False
    assert len(store.list_memories()) == 1
    assert store.delete_memory(mem.id) is True
    assert store.list_memories() == []


def test_info_size_and_name(store, mem):
    """TestApi.test_info, TestApi.test_mems (mem_info), TestGetInfo.test_one_record"""
    assert store.memory_size(mem.id) == 0
    add(store, mem.id, source="foo", trans="bar")
    assert store.memory_size(mem.id) == 1
    assert store.get_memory(mem.id).name == "ApiTester"


def test_mems_none(store):
    """TestApi.test_mems_none"""
    assert store.get_memory(2) is None


# ---------------------------------------------------------------------------- add


def test_add_mem_doesnt_exist(store, mem):
    """TestAdd.test_mem_doesnt_exist, TestAddOneSource.test_mem_doesnt_exist"""
    with pytest.raises(NotFound):
        add(store, 3, source="added spam", trans="added ham")
    store.set_setting("one_trans_per_source", True)
    with pytest.raises(NotFound):
        add(store, 3, source="added spam", trans="added ham")


def test_add_one(store, mem):
    """TestAdd.test_one, TestAdd.test_add_simple_record, TestAdd.test_simple_mem"""
    rec = add(store, mem.id, source="added spam", trans="added egg")
    assert (rec.source, rec.trans, rec.memory_id) == ("added spam", "added egg", mem.id)
    assert store.find_records(mem.id, lambda r: (r.source, r.trans) == ("added spam", "added egg"), None) == [rec]


def test_add_two(store, mem):
    """TestAdd.test_two"""
    rec1 = add(store, mem.id, source="added spam", trans="added ham")
    rec2 = add(store, mem.id, source="added spam2", trans="added ham2")
    assert (rec1.id, rec2.id) == (1, 2)


def test_add_dup_and_twice(store, mem):
    """TestAdd.test_dup, TestAdd.test_simple_twice"""
    rec1, created1 = store.upsert_record(mem.id, {"source": "added spam", "trans": "added ham"})
    rec2, created2 = store.upsert_record(mem.id, {"source": "added spam", "trans": "added ham"})
    assert (created1, created2) == (True, False)
    assert (rec1.source, rec1.trans, rec1.id) == (rec2.source, rec2.trans, rec2.id)
    assert store.memory_size(mem.id) == 1


def test_added_records_existing_key_returns_its_id(store, mem):
    """TestAdd.test_added_records"""
    add(store, mem.id, source="other", trans="x")
    add(store, mem.id, source="other2", trans="x")
    existing = add(store, mem.id, source="spam", trans="egg")
    assert existing.id == 3
    item = add(store, mem.id, source="spam", trans="egg")
    assert (item.source, item.trans, item.memory_id, item.id) == ("spam", "egg", mem.id, 3)


@pytest.mark.parametrize("source, trans", [("", "added egg"), ("xxx", "")])
def test_add_no_source_or_no_trans(store, mem, source, trans):
    """TestRecordById.test_add_no_source, TestRecordById.test_add_no_trans"""
    with pytest.raises(ValueError):
        add(store, mem.id, source=source, trans=trans)


def test_add_one_source(store, mem):
    """TestAddOneSource.test_one, test_two_same_source, test_dup"""
    store.set_setting("one_trans_per_source", True)
    rec1 = add(store, mem.id, source="added spam", trans="added ham")
    assert (rec1.source, rec1.trans) == ("added spam", "added ham")
    rec2 = add(store, mem.id, source="added spam", trans="added ham2")
    assert (rec1.id, rec2.id) == (1, 1)
    rec3 = add(store, mem.id, source="added spam", trans="added ham2")
    assert (rec3.id, rec3.trans) == (1, "added ham2")


# ---------------------------------------------------------------------------- record by id


def test_record_by_id(store, mem):
    """TestRecordById.test_simple, test_wrong_memory, test_wrong_recid"""
    rec = add(store, mem.id, source="added spam", trans="added egg")
    got = store.get_record(mem.id, rec.id)
    assert (got.source, got.memory_id) == ("added spam", mem.id)
    assert store.get_record(mem.id + 1, rec.id) is None
    assert store.get_record(mem.id, rec.id + 1) is None
    assert store.memory_size(mem.id) == 1


# ---------------------------------------------------------------------------- update


def test_update_simple_record_keeps_defaults(store, mem):
    """TestUpdate.test_simple_record, TestUpdate.test_j, TestUpdate.test_j_unicode"""
    rec = add(store, mem.id, source="xxx", trans="yyy")
    for source, trans in [("updated spam", "updated egg"), ("日本語", "カタカナ")]:
        data = store.update_record(mem.id, rec.id, {"source": source, "trans": trans})
        assert (data.source, data.trans) == (source, trans)
        assert (data.reliability, data.validated, data.ref_count) == (0, False, 0)


def test_update_other_values(store, mem):
    """TestUpdate.test_other_values"""
    rec = add(store, mem.id, source="xxx", trans="yyy")
    data = store.update_record(mem.id, rec.id, {
        "source": "updated spam", "trans": "updated egg", "reliability": 4, "ref_count": 3,
        "validated": True, "created_by": "Thunder", "modified_by": "Mountain",
    })
    assert (data.source, data.trans, data.reliability, data.validated, data.ref_count) == (
        "updated spam", "updated egg", 4, True, 3)
    assert (data.created_by, data.modified_by) == ("Thunder", "Mountain")


def test_update_date_created_only_when_given(store, mem):
    """TestUpdate.test_created_not_changed"""
    rec = add(store, mem.id, source="xxx", trans="yyy", date_created="2000-10-10T10:10:10Z")
    kept = store.update_record(mem.id, rec.id, {"source": "spam"})
    assert kept.date_created == datetime(2000, 10, 10, 10, 10, 10, tzinfo=UTC)
    data = store.update_record(mem.id, rec.id, {"trans": "eggs", "date_created": "2010-10-10T10:10:10Z"})
    assert data.date_created.year == 2010


def test_update_wrong_memory_or_missing_memory(store, mem):
    """TestUpdate.test_bad_memid, TestUpdate.test_no_mem"""
    rec = add(store, mem.id, source="xxx", trans="yyy")
    with pytest.raises(NotFound):
        store.update_record(mem.id + 1, rec.id, {"source": "updated spam"})
    assert store.get_record(mem.id, rec.id).source == "xxx"


def test_update_nonexistent_is_not_found(store, mem):
    """TestUpdate.test_nonexistent (2.x added the record; C2/C5 make it NotFound / 404)"""
    with pytest.raises(NotFound):
        store.update_record(mem.id, 1, {"source": "updated spam", "trans": "updated egg"})
    assert store.memory_size(mem.id) == 0


def test_update_to_dup_is_a_conflict(store, mem):
    """TestUpdate.test_to_dup (2.x merged the records; C2/C5 make it KeyConflict / 409)"""
    rec1 = add(store, mem.id, source="xxx", trans="yyy")
    add(store, mem.id, source="spam", trans="eggs")
    with pytest.raises(KeyConflict):
        store.update_record(mem.id, rec1.id, {"source": "spam", "trans": "eggs"})
    assert store.memory_size(mem.id) == 2


def test_update_reliability_then_record_still_matchable(store, mem):
    """TestUpdate.test_reliability_then_find (store part; the search itself is step 07)"""
    rec = add(store, mem.id, source="xxx", trans="yyy")
    store.update_record(mem.id, rec.id, {"reliability": 4})
    assert [e[0] for e in store.match_entries(mem.id)] == [rec.id]
    assert store.get_record(mem.id, rec.id).reliability == 4


# ---------------------------------------------------------------------------- delete


def test_delete_existing_and_non_existing(store, mem):
    """TestDelete.test_existing, TestDelete.test_non_existing"""
    rec = add(store, mem.id, source="added spam", trans="added egg")
    assert store.delete_record(mem.id, rec.id + 1) is False
    assert store.memory_size(mem.id) == 1
    assert store.delete_record(mem.id, rec.id) is True
    assert store.memory_size(mem.id) == 0


def test_delete_through_the_wrong_memory(store, mem):
    """TestDelete.test_mem_non_existing"""
    rec = add(store, mem.id, source="spam", trans="egg")
    assert store.delete_record(mem.id + 1, rec.id) is False
    assert store.memory_size(mem.id) == 1


# ---------------------------------------------------------------------------- ranges and pages


def test_get_range_and_pages(store, mem):
    """TestAdd.test_get_range_*, test_get_page_*, test_num_pages_two (ordered by id now)"""
    recs = [add(store, mem.id, source=s, trans=t) for s, t in [("aaa", "xxx"), ("bbb", "yyy"), ("ccc", "zzz")]]
    assert store.list_records(mem.id, 0, 1) == recs[:1]
    assert store.list_records(mem.id, 1, 1) == recs[1:2]
    assert store.list_records(mem.id, 0, 10) == recs
    assert store.list_records(mem.id, 0, 3) == recs
    assert store.list_records(mem.id, 0, 2) == recs[:2]
    assert store.list_records(mem.id, 2, 2) == recs[2:]
    assert store.memory_size(mem.id) == 3
