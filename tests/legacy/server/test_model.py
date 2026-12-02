#coding: UTF8
"""
2.x model tests, ported to memoryserves.model and memoryserves.store (step 03).

Record cmp values (``source_cmp``/``trans_cmp``) are no longer record attributes. The store's
match cache holds them, so the cmp tests read ``store.match_entries``.

Tests for behaviour later steps port are kept as written for 2.x and marked ``legacy_port``:
step 06 (2.x date strings, the SQLAlchemy ``legacy`` classes and the pickle repair helpers in
``dataloader``). Deleted tests are listed in the step 03 execution record. ``TestUser`` (users
and password hashes) was ported in step 04 to the store and ``memoryserves.auth``.
"""

import datetime
import hashlib
import time
import unittest

import pytest

from memoryserves import auth, model
from memoryserves_2x import dataloader
from memoryserves_2x import model as model_2x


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

@pytest.mark.legacy_port  # step 06: 2.x "YYYY/MM/DD hh:mm:ss" date strings
class TestModelFuncs(unittest.TestCase):
    def test_bad_date(self):
        bad_date = "??:00:00 00:00:00"
        thedate = model_2x.parse_time(bad_date)
        assert str(thedate).startswith("201"), thedate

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

@pytest.mark.legacy_port  # step 06: the 2.x SQLAlchemy legacy.Record class
class TestRecordModel(unittest.TestCase):

    def test_cmp(self):
        rec = model_2x.Record("<strong>spam</strong>", """<font style="color: red">egg</font>""")

        assert rec.source_cmp == "spam", rec.source_cmp
        assert rec.trans_cmp == "egg", rec.trans_cmp

    def test_cmp_complex(self):
        rec = model_2x.Record("""I <b>love <i>spam</i></b> in the morning!""", """<font style="color: red">egg</font>""")

        assert rec.source_cmp.lower() == "i love spam in the morning!", rec.source_cmp

    def test_id(self):
        rec = model_2x.Record("source", "trans", id="3")
        assert rec.id == 3, rec

    def test_id_none(self):
        rec = model_2x.Record("source", "trans")
        assert rec.id == 0, rec

    def test_memory_id(self):
        rec = model_2x.Record("source", "trans", memory_id="3")
        assert rec.memory_id == 3, rec

    def test_memory_id_none(self):
        rec = model_2x.Record("source", "trans")
        assert rec.memory_id == 0, rec

    def test_validated_False(self):
        rec = model_2x.Record("x", "y", validated=False)
        assert rec.validated == False, rec

    def test_validated_True(self):
        rec = model_2x.Record("x", "y", validated=True)
        assert rec.validated == True, rec

    def test_validated_str_False(self):
        rec = model_2x.Record("x", "y", validated="False")
        assert rec.validated == False, rec

    def test_validated_str_True(self):
        rec = model_2x.Record("x", "y", validated="True")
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


@pytest.mark.legacy_port  # step 06: repairs of 2.x pickled records
class TestMassageRecords(unittest.TestCase):
    def test_empty(self):
        records = {}

        mrecords = dict((model_2x.MAKE_KEY(r), r) for r in dataloader.massage_records(records))

        assert mrecords == {}, mrecords

    def test_dicts(self):
        records = { 1 : dict(source="foo", trans="bar"),
                    2 : dict(source="spam", trans="eggs")}

        mrecords = dict((model_2x.MAKE_KEY(r), r) for r in dataloader.massage_records(records))

        key1 = model_2x.MAKE_KEY(records[1])
        assert mrecords[key1].source == "foo", mrecords[key1].source
        key2 = model_2x.MAKE_KEY(records[2])
        assert mrecords[key2].trans == "eggs", mrecords[key2].trans

    def test_records(self):
        records = { 1 : model_2x.MemoryRecord(source="foo", trans="bar"),
                    2 : model_2x.MemoryRecord(source="spam", trans="eggs")}

        mrecords = dict((model_2x.MAKE_KEY(r), r) for r in dataloader.massage_records(records))

        key1 = model_2x.MAKE_KEY(records[1])
        assert mrecords[key1].source == "foo", mrecords[key1].source
        key2 = model_2x.MAKE_KEY(records[2])
        assert mrecords[key2].trans == "eggs", mrecords[key2].trans

@pytest.mark.legacy_port  # step 06: repairs of 2.x pickled memories
class TestMassageMemories(unittest.TestCase):

    def test_records(self):
        records = { 1 : model_2x.MemoryRecord(source="foo", trans="bar"),
                    2 : model_2x.MemoryRecord(source="spam", trans="eggs")}
        memories = { 1 : model_2x.TranslationMemory(dict(records=records,
                                                      name="test_dicts",
                                                      id=1))}

        dataloader.massage_memories(memories)

        key1 = model_2x.MAKE_KEY(records[1])
        key2 = model_2x.MAKE_KEY(records[2])
        assert memories[1].mem["records"][key1].source == "foo", records
        assert memories[1].mem["records"][key2].trans == "eggs", records

@pytest.mark.legacy_port  # step 06: the 2.x SQLAlchemy legacy.Memory class
class TestMemory(unittest.TestCase):
    def test_created(self):
        mem = model_2x.Memory("TestMemory", "m", created_on="2008/03/13 09:41:45")
        t = mem.created_on

        assert t.year == 2008, t
        assert t.month == 3, t
        assert t.day == 13, t
        assert t.hour == 9, t
        assert t.minute == 41, t
        assert t.second == 45, t

    def test_records_empty(self):
        mem = model_2x.Memory("TestMemory", "m", created_on="2008/03/13 09:41:45")
        assert mem.records == [], mem.records

@pytest.mark.legacy_port  # step 06: 2.x "YYYY/MM/DD hh:mm:ss" date strings
class TestModelParsing(unittest.TestCase):
    def test_parse_time_none(self):
        t = model_2x.parse_time(None)
        year = str(time.localtime()[0])
        assert str(t).startswith(year), t

    def test_parse_time_str(self):
        t = model_2x.parse_time("2008/01/01 12:12:12")
        assert t.year == 2008, t
        assert t.month == 1, t
        assert t.day == 1, t
        assert t.hour == 12, t
        assert t.minute == 12, t
        assert t.second == 12, t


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

@pytest.mark.legacy_port  # step 06: the 2.x SQLAlchemy legacy.Record class
class TestRecord(unittest.TestCase):
    def test_created(self):
        rec = model_2x.Record("spam", "egg", date_created="2008/03/13 09:41:45")

        t = rec.date_created

        assert t.year == 2008, t
        assert t.month == 3, t
        assert t.day == 13, t
        assert t.hour == 9, t
        assert t.minute == 41, t
        assert t.second == 45, t

    def test_validated_true(self):
        rec = model_2x.Record("spam", "egg", validated="true")
        assert rec.validated == True, rec.validated

    def test_validated_false(self):
        rec = model_2x.Record("spam", "egg", validated="false")
        assert rec.validated == False, rec.validated

    def test_validated_zero(self):
        rec = model_2x.Record("spam", "egg", validated=0)
        assert rec.validated == False, rec.validated

    def test_extra_key(self):
        rec = model_2x.Record("spam", "egg", foo="bar")
        assert rec.source == "spam"
        assert rec.trans == "egg"
