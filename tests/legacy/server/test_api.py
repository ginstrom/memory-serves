#coding: UTF8
"""
Enter module description here.

"""
import unittest

from ..compat import raises

from memoryserves_2x import api
from memoryserves_2x import model
from memoryserves_2x import settings
from memoryserves_2x import model
from memoryserves_2x import main
from memoryserves_2x import search
from .. import fake_cherrypy

from ..apitest_base import ApiTester
from ..usertests import UserTestsDb
import pytest

pytestmark = pytest.mark.legacy_port


class TestRec2D(unittest.TestCase):

    def test_simple(self):
        rec = model.Record("spam", "egg")
        rec.id = 1
        rec.memory_id = 1
        d = api.rec2d(rec)
        assert rec.source == d["source"], (rec, d)
        assert rec.trans == d["trans"], (rec, d)

    def test_simple_last_modified(self):
        rec = model.Record("spam", "egg")
        rec.id = 1
        rec.memory_id = 1
        d = api.rec2d(rec)
        assert rec.last_modified == d["last_modified"], (rec, d)


class TestGetInfo(ApiTester):

    def test_no_mem(self):
        info = self.api.get_info("2")
        assert info is None, info

    def test_one_record(self):
        self.add_record("foo", "bar")
        info = self.api.get_info("1")
        assert "records" not in info, info
        assert info["size"] == 1, info
        assert info["name"] == "ApiTester", info
        assert info["source_language"] == "Default", info
        assert info["target_language"] == "Default", info










def getmem(memid):
    return model.Data.memories[memid]













class TestAdd(ApiTester):






    def test_simple_mem(self):
        self.api.add("1", source="added spam", trans="added egg")
        mem = getmem(1).mem
        rec = mem["records"][("added spam", "added egg")]
        assert rec.source == "added spam", rec
        assert rec.trans == "added egg", rec












class TestGetUser(ApiTester):
    def test_nomatch(self):
        name = self.api.getuser()
        assert name == "Ryan-PC", name

    def test_noip(self):
        user = model.User("Sam", "admin", "secret", "1.1.1.1")
        user.id = 1
        model.Data.users[1] = model.user2d(user)

        name = self.api.getuser()
        assert name == "Ryan-PC", name

    def test_ip_nomatch(self):
        user = model.User("Sam", "admin", "secret", "1.1.1.1")
        user.id = 1
        model.Data.users[1] = model.user2d(user)

        api.cherrypy.request.remote.ip = "2.2.2.2"

        name = self.api.getuser()
        assert name == "Ryan-PC", name

    def test_ip_match(self):
        user = model.User("Sam", "admin", "secret", "1.1.1.1")
        user.id = 1
        model.Data.users[1] = model.user2d(user)

        api.cherrypy.request.remote.ip = "1.1.1.1"

        name = self.api.getuser()
        assert name == "Sam", name


class TestApi(ApiTester):




    def test_synch_prefs_and_mem_true(self):
        prefs = {}
        prefs["normalize_case"] = True
        prefs["normalize_hira"] = True
        prefs["normalize_width"] = True

        mem = getmem(1)
        self.api.synch_prefs_and_mem(prefs, mem)

        mem = getmem(1)

        assert mem.mem["normalize_case"], mem
        assert mem.mem["normalize_hira"], mem
        assert mem.mem["normalize_width"], mem

    def test_synch_prefs_and_mem_false(self):
        prefs = {}
        prefs["normalize_case"] = False
        prefs["normalize_hira"] = False
        prefs["normalize_width"] = False

        mem = getmem(1)
        self.api.synch_prefs_and_mem(prefs, mem)

        mem = getmem(1)

        assert not mem.mem["normalize_case"], mem
        assert not mem.mem["normalize_hira"], mem
        assert not mem.mem["normalize_width"], mem




class TestLogin(UserTestsDb):

    def setUp(self):
        self.api = api.Api()
        UserTestsDb.setUp(self)


    @raises(Exception)
    def test_user_does_not_exist(self):
        self.api.login("spam", "foo")


class TestGlossStuff(unittest.TestCase):
    def test_gloss_sort_key(self):
        record = model.MemoryRecord("1234", "abc")
        assert api.gloss_sort_key(record) == 4, api.gloss_sort_key(record)

    def test_gloss_sort_key_richtext(self):
        record = model.MemoryRecord("<foo>1234</foo>", "abc")
        assert api.gloss_sort_key(record) == 4, api.gloss_sort_key(record)

    def test_gloss_matches_sorted(self):
        rec1 = model.MemoryRecord("1234", "abc")
        rec2 = model.MemoryRecord("123", "abc")
        rec3 = model.MemoryRecord("12", "abc")
        records = [rec3, rec1, rec2]

        matches = api.gloss_matches_sorted(records)
        m1, m2, m3 = matches
        print("m1:", m1.source)
        print("m2:", m2.source)
        print("m3:", m3.source)
        assert matches == [rec1, rec2, rec3], matches
