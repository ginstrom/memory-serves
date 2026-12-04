#coding: UTF8
"""
2.x model tests, ported to memoryserves.model and memoryserves.store (step 03).

Record cmp values (``source_cmp``/``trans_cmp``) are no longer record attributes. The store's
match cache holds them, so the cmp tests read ``store.match_entries``.

Deleted tests are listed in the step 03 execution record. ``TestUser`` (users and password
hashes) was ported in step 04 to the store and ``memoryserves.auth``. Step 06 ported the 2.x date
strings, the SQLAlchemy ``legacy`` classes and the pickle repair helpers in ``dataloader`` to
``memoryserves.legacy_import``, which maps 2.x data on import.
"""

import datetime
import hashlib
import time
import unittest

import pytest

from memoryserves import auth, legacy_import, model
from tests.py2pickle import Py2Record, dumps2


def _local(*args):
    """A naive 2.x time as the import stores it: local time in UTC, whole seconds."""
    return datetime.datetime(*args).astimezone(datetime.UTC).replace(microsecond=0)


def _record(source, trans, **fields):
    return model.Record(id=0, memory_id=0, source=source, trans=trans, **fields)


def _add(store, source, trans, **fields):
    mems = store.list_memories()
    mem = mems[0] if mems else store.create_memory(dict(name="t", memtype="m"))
    rec, _ = store.upsert_record(mem.id, dict(source=source, trans=trans, **fields))
    return rec


def _cmp(store, rec):
    entries = {rid: (scmp, tcmp) for rid, scmp, tcmp in store.match_entries(rec.memory_id)}
    return entries[rec.id]


class TestIsKeyValid(unittest.TestCase):
    def test_string_true(self):
        key = "foo"
        assert model.is_key_valid(key)
    def test_string_false(self):
        key = ""
        assert not model.is_key_valid(key)
    def test_tuple_true(self):
        key = ("foo", "bar")
        assert model.is_key_valid(key)
    def test_tuple_false_one(self):
        key = ("foo", None)
        assert not model.is_key_valid(key)
    def test_tuple_false_two(self):
        key = (None, None)
        assert not model.is_key_valid(key)

class TestMakeKeyBoth(unittest.TestCase):
    def test_empty(self):
        key = model.make_key_both({})
        assert key == ('', ''), key
    def test_aaa_bbb(self):
        key = model.make_key_both(dict(source='aaa', trans='bbb'))
        assert key == ('aaa', 'bbb'), key
    def test_record(self):
        rec = _record("x", "y")
        key = model.make_key_both(rec)
        assert key == ('x', 'y'), key

class TestMakeKeySource(unittest.TestCase):
    def test_empty(self):
        key = model.make_key_source({})
        assert key == '', key
    def test_aaa_bbb(self):
        key = model.make_key_source(dict(source='aaa', trans='bbb'))
        assert key == 'aaa', key
    def test_record(self):
        rec = _record("x", "y")
        key = model.make_key_source(rec)
        assert key == 'x', key

class TestModelFuncs(unittest.TestCase):
    """2.x replaced an unreadable date with the current time; the import leaves it empty (step 06)."""

    def test_bad_date(self):
        bad_date = "??:00:00 00:00:00"
        thedate = legacy_import.legacy_time(bad_date)
        assert thedate is None, thedate

class TestUser:
    """2.x ``model.User`` (step 04): users are store rows, passwords go through ``auth``.

    2.x stored ``md5(password)`` unsalted; a new user now gets a salted scrypt hash, and an
    imported 2.x hash (``md5$<hex>``) still verifies and asks for a rehash. 2.x ranks
    (admin 3, user 2, guest 1, other 0) are now roles: ``auth.role_for`` maps any other role
    string to ``anon``, rank 0.
    """

    def test_create(self, store):
        user = store.create_user("ryan", "admin", auth.hash_password("secret"), ip="1.1.1.1")
        assert user.name == "ryan"
        assert user.password_hash.startswith("scrypt$")
        assert user.password_hash != hashlib.md5(b"secret").hexdigest()
        assert user.ip == "1.1.1.1"

    def test_create_id(self, store):
        store.bulk_load([], [], [model.User(id=3, name="ryan", role="admin", password_hash="md5$", ip="1.1.1.1")], {}, [])
        assert store.get_user_by_name("ryan").id == 3

    def test_passwords_match(self, store):
        user = store.create_user("ryan", "admin", auth.hash_password("secret"), ip="1.1.1.1")
        assert auth.verify_password("secret", user.password_hash)[0]

    def test_passwords_match_false(self, store):
        user = store.create_user("ryan", "admin", auth.hash_password("secret"), ip="1.1.1.1")
        assert not auth.verify_password("public", user.password_hash)[0]

    def test_passwords_match_imported_2x_hash(self, store):
        user = store.create_user("ryan", "admin", "md5$" + hashlib.md5(b"secret").hexdigest())
        assert auth.verify_password("secret", user.password_hash) == (True, True)
        assert auth.verify_password("public", user.password_hash) == (False, False)

    # Ranks
    def test_rank_admin(self):
        assert auth.role_for(_user("admin")) == "admin"
    def test_rank_user(self):
        assert auth.role_for(_user("user")) == "user"
    def test_rank_guest(self):
        assert auth.role_for(_user("guest")) == "guest"
    def test_rank_anon(self):
        assert auth.role_for(_user("")) == "anon"
    def test_rank_spam(self):
        assert auth.role_for(_user("spam")) == "anon"


def _user(role):
    return model.User(id=1, name="ryan", role=role, password_hash="md5$", ip="1.1.1.1")


class TestMemoryRecord:

    def test_cmp(self, store):
        rec = _add(store, "<strong>spam</strong>", """<font style="color: red">egg</font>""")

        source_cmp, trans_cmp = _cmp(store, rec)
        assert source_cmp == "spam", source_cmp
        assert trans_cmp == "egg", trans_cmp

    def test_cmp_complex(self, store):
        rec = _add(store, """I <b>love <i>spam</i></b> in the morning!""", """<font style="color: red">egg</font>""")

        source_cmp, _ = _cmp(store, rec)
        assert source_cmp.lower() == "i love spam in the morning!", source_cmp

    def test_validated_False(self, store):
        rec = _add(store, "x", "y", validated=False)
        assert rec.validated == False, rec

    def test_validated_True(self, store):
        rec = _add(store, "x", "y", validated=True)
        assert rec.validated == True, rec

    def test_validated_str_False(self, store):
        rec = _add(store, "x", "y", validated="False")
        assert rec.validated == False, rec

    def test_validated_str_True(self, store):
        rec = _add(store, "x", "y", validated="True")
        assert rec.validated == True, rec

    def test_key(self, store):
        rec = _add(store, "x", "y", validated="True")
        assert model.make_key_both(rec) == ("x", "y"), rec

class TestRecordModel(unittest.TestCase):
    """2.x ``legacy.Record`` (the SQLAlchemy row class) is gone; ``legacy_import.record_from_2x``
    maps its rows (step 06). Its ``source_cmp``/``trans_cmp`` are the store's match cache now
    (``TestMemoryRecord``), so the two cmp tests were dropped. A record belongs to the memory
    that holds it, so ``memory_id`` comes from there."""

    def test_id(self):
        rec = legacy_import.record_from_2x(dict(source="source", trans="trans", id="3"), 1)
        assert rec.id == 3, rec

    def test_id_none(self):
        rec = legacy_import.record_from_2x(dict(source="source", trans="trans"), 1)
        assert rec.id == 0, rec

    def test_memory_id(self):
        rec = legacy_import.record_from_2x(dict(source="source", trans="trans", memory_id="9"), 3)
        assert rec.memory_id == 3, rec

    def test_validated_False(self):
        rec = legacy_import.record_from_2x(dict(source="x", trans="y", validated=False), 1)
        assert rec.validated == False, rec

    def test_validated_True(self):
        rec = legacy_import.record_from_2x(dict(source="x", trans="y", validated=True), 1)
        assert rec.validated == True, rec

    def test_validated_str_False(self):
        rec = legacy_import.record_from_2x(dict(source="x", trans="y", validated="False"), 1)
        assert rec.validated == False, rec

    def test_validated_str_True(self):
        rec = legacy_import.record_from_2x(dict(source="x", trans="y", validated="True"), 1)
        assert rec.validated == True, rec

class TestVariousModelStuff(unittest.TestCase):
    def test_parse_validated_keyerr(self):
        value = model.parse_validated("foo")
        assert value == True, value

    def test_percent_validated(self):
        records = [_record(source="foo", trans="bar", validated=model.parse_validated("true")),
                   _record(source="spam", trans="eggs", validated=model.parse_validated("false"))]
        percent = model.percent_validated(records)
        assert percent == .5, percent

    def test_percent_validated_empty(self):
        assert model.percent_validated([]) == 0

    def test_reliability_stats(self):
        records = [_record(source="foo", trans="bar", reliability=4),
                   _record(source="spam", trans="eggs", reliability=8)]
        low, high, ave = model.reliability_stats(records)

        assert low == 4, low
        assert high == 8, high
        assert ave == 6.0, ave

    def test_reliability_stats_empty(self):
        assert model.reliability_stats([]) == (0, 0, 0.0)


class TestMassageRecords:
    """2.x ``dataloader.massage_records``: pickled records may be ``MemoryRecord`` objects or dicts
    (step 06: ``legacy_import.parse_pickled``, with stand-in pickles from ``tests/py2pickle.py``)."""

    @staticmethod
    def records(records):
        loaded = legacy_import.loads(dumps2({b"memories": {1: {b"name": "m", b"records": records}}}))
        mem = legacy_import.parse_pickled(loaded).memories[0]
        return {(r.source, r.trans): r for r in (legacy_import.record_from_2x(f, mem["id"]) for f in mem["records"])}

    def test_empty(self):
        assert self.records({}) == {}

    def test_dicts(self):
        mrecords = self.records({1: {b"source": "foo", b"trans": "bar"}, 2: {b"source": "spam", b"trans": "eggs"}})
        assert mrecords[("foo", "bar")].source == "foo"
        assert mrecords[("spam", "eggs")].trans == "eggs"

    def test_records(self):
        mrecords = self.records({1: Py2Record({b"source": "foo", b"trans": "bar"}),
                                 2: Py2Record({b"source": "spam", b"trans": "eggs"})})  # fmt: skip
        assert mrecords[("foo", "bar")].source == "foo"
        assert mrecords[("spam", "eggs")].trans == "eggs"

class TestMassageMemories:
    """2.x ``dataloader.massage_memories`` (step 06: ``legacy_import.parse_pickled``)."""

    def test_records(self):
        records = {1: Py2Record({b"source": "foo", b"trans": "bar"}), 2: Py2Record({b"source": "spam", b"trans": "eggs"})}
        loaded = legacy_import.loads(dumps2({b"memories": {1: {b"records": records, b"name": "test_dicts", b"id": 1}}}))
        mem = legacy_import.parse_pickled(loaded).memories[0]
        assert [(r["source"], r["trans"]) for r in mem["records"]] == [("foo", "bar"), ("spam", "eggs")]

class TestMemory(unittest.TestCase):
    """2.x ``legacy.Memory`` (the SQLAlchemy row class) is gone; ``legacy_import.memory_from_2x``
    maps its rows (step 06). Times become UTC."""

    def test_created(self):
        mem = legacy_import.memory_from_2x(dict(id=1, name="TestMemory", memtype="m", created_on="2008/03/13 09:41:45"))
        assert mem.created_on == _local(2008, 3, 13, 9, 41, 45), mem.created_on

    def test_records_empty(self):
        data = legacy_import.parse_pickled({"memories": {1: {"name": "TestMemory", "memtype": "m"}}})
        assert data.memories[0]["records"] == []

class TestModelParsing(unittest.TestCase):
    """2.x ``parse_time`` (step 06: ``legacy_import.legacy_time``). No time stays no time; 2.x
    used the current time."""

    def test_parse_time_none(self):
        assert legacy_import.legacy_time(None) is None

    def test_parse_time_str(self):
        t = legacy_import.legacy_time("2008/01/01 12:12:12")
        assert t == _local(2008, 1, 1, 12, 12, 12), t

class TestUpdateRecValues:
    """2.x ``MemoryRecord.update``, now ``Store.update_record``."""

    @pytest.fixture(autouse=True)
    def _rec(self, store):
        self.store = store
        self.rec = _add(store, "foo", "bar")

    def update(self, values):
        return self.store.update_record(self.rec.memory_id, self.rec.id, values)

    def test_source(self):
        rec = self.update(dict(source="<b>spam</b>"))
        assert rec.source == "<b>spam</b>", rec
        assert _cmp(self.store, rec)[0] == "spam", rec

    def test_source_j(self):
        rec = self.update(dict(source="<b>本日は晴天なり</b>"))
        assert rec.source == "<b>本日は晴天なり</b>", rec
        assert _cmp(self.store, rec)[0] == "本日ハ晴天ナリ", rec

    def test_trans(self):
        rec = self.update(dict(trans="<b>spam</b>"))
        assert rec.trans == "<b>spam</b>", rec
        assert _cmp(self.store, rec)[1] == "spam", rec

    def test_date_created(self):
        rec = self.update(dict(date_created="2008-01-01T10:10:10Z"))
        assert rec.date_created == datetime.datetime(2008, 1, 1, 10, 10, 10, tzinfo=datetime.UTC), rec

    def test_last_modified(self):
        rec = self.update(dict(last_modified="2008-01-01T10:10:10Z"))
        assert rec.last_modified == datetime.datetime(2008, 1, 1, 10, 10, 10, tzinfo=datetime.UTC), rec

    def test_reliability(self):
        rec = self.update(dict(reliability="5"))
        assert rec.reliability == 5, rec

    def test_validated_true(self):
        rec = self.update(dict(validated="true"))
        assert rec.validated == True, rec

    def test_validated_false(self):
        self.update(dict(validated="True"))
        rec = self.update(dict(validated="false"))
        assert rec.validated == False, rec

    def test_ref_count(self):
        rec = self.update(dict(ref_count="5"))
        assert rec.ref_count == 5, rec

    def test_context(self):
        rec = self.update(dict(context="hello"))
        assert rec.context == "hello", rec

    def test_context_j(self):
        rec = self.update(dict(context="日本語"))
        assert rec.context == "日本語", rec

    def test_created_by(self):
        rec = self.update(dict(created_by="hello"))
        assert rec.created_by == "hello", rec

    def test_created_by_j(self):
        rec = self.update(dict(created_by="日本語"))
        assert rec.created_by == "日本語", rec

    def test_modified_by(self):
        rec = self.update(dict(modified_by="hello"))
        assert rec.modified_by == "hello", rec

    def test_source_and_reliability(self):
        rec = self.update(dict(source="<b>spam</b>", reliability="9"))
        assert rec.source == "<b>spam</b>", rec
        assert _cmp(self.store, rec)[0] == "spam", rec
        assert rec.reliability == 9, rec

class TestRecord(unittest.TestCase):
    """2.x ``legacy.Record`` rows (step 06: ``legacy_import.record_from_2x``)."""

    def test_created(self):
        rec = legacy_import.record_from_2x(dict(source="spam", trans="egg", date_created="2008/03/13 09:41:45"), 1)
        assert rec.date_created == _local(2008, 3, 13, 9, 41, 45), rec.date_created

    def test_validated_true(self):
        rec = legacy_import.record_from_2x(dict(source="spam", trans="egg", validated="true"), 1)
        assert rec.validated == True, rec.validated

    def test_validated_false(self):
        rec = legacy_import.record_from_2x(dict(source="spam", trans="egg", validated="false"), 1)
        assert rec.validated == False, rec.validated

    def test_validated_zero(self):
        rec = legacy_import.record_from_2x(dict(source="spam", trans="egg", validated=0), 1)
        assert rec.validated == False, rec.validated

    def test_extra_key(self):
        rec = legacy_import.record_from_2x(dict(source="spam", trans="egg", foo="bar"), 1)
        assert rec.source == "spam"
        assert rec.trans == "egg"
