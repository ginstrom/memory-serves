#coding: UTF8
"""
Unit tests for the `repository` module

Step 03 ports the record-key and record parts: memory creation (``Store.create_memory``), the
one-translation-per-source key (``Store`` setting) and the memory search-and-replace data side
(``search.replace_find``/``replace_record``/``replace_all``). The pages, uploads and downloads
are steps 05 and 08, and those tests stay marked ``legacy_port``. Deleted tests are listed in the
step 03 execution record.
"""

import unittest
import datetime
import io as StringIO
import logging

from ..compat import raises
from lxml import objectify

from .. import fake_cherrypy
from ..fake_cherrypy import FakeSqlAlchemySession as FakeSession
from .. import utils
from memoryserves_2x import main
from memoryserves_2x import model
from memoryserves_2x import search
from memoryserves_2x import cherrybase
from memoryserves_2x import presentation
from memoryserves_2x import settings
from memoryserves_2x import loc
from memoryserves_2x import repository
from memoryserves import search as search_3
from ..data import GLOSS_1
import pytest

UTC = datetime.timezone.utc

repository.logger.setLevel(logging.DEBUG)

MEM_1 = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by Felix v 1.2 -->
<memory>
    <head>
        <creator>Owner</creator>
        <created_on>2006/02/07 07:26:15</created_on>
        <creation_tool>Felix</creation_tool>
        <creation_tool_version>1.2</creation_tool_version>
        <num_records>1</num_records>
        <locked>false</locked>
        <is_memory>true</is_memory>
    </head>
    <records>
        <record>
            <id>11</id>
            <source><![CDATA[source 1]]></source>
            <trans><![CDATA[trans 1]]></trans>
            <date_created>2006/02/07 09:34:49</date_created>
            <last_modified>2006/02/07 09:34:49</last_modified>
            <reliability>0</reliability>
            <validated>false</validated>
            <ref_count>0</ref_count>
        </record>
    </records>
</memory>"""

MEM_2 = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by Felix v 1.2 -->
<memory>
    <head>
        <creator>Owner</creator>
        <created_on>2006/02/07 07:26:15</created_on>
        <creation_tool>Felix</creation_tool>
        <creation_tool_version>1.2</creation_tool_version>
        <num_records>1</num_records>
        <locked>false</locked>
        <is_memory>true</is_memory>
    </head>
    <records>
        <record>
            <source><![CDATA[source 2]]></source>
            <trans><![CDATA[trans 2]]></trans>
            <date_created>2006/02/07 09:34:49</date_created>
            <last_modified>2006/02/07 09:34:49</last_modified>
            <reliability>0</reliability>
            <validated>false</validated>
            <ref_count>0</ref_count>
        </record>
    </records>
</memory>"""

MEM_EMPTY = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by Felix v 1.2 -->
<memory>
    <head>
        <creator>Owner</creator>
        <created_on>2006/02/07 07:26:15</created_on>
        <creation_tool>Felix</creation_tool>
        <creation_tool_version>1.2</creation_tool_version>
        <num_records>0</num_records>
        <locked>false</locked>
        <is_memory>true</is_memory>
    </head>
    <records>
    </records>
</memory>"""

class Source:
    def __init__(self, name, text):
        self.filename = name
        self.file = StringIO.StringIO(text)

@pytest.mark.legacy_port  # step 05: adding an uploaded Felix memory file
class TestRepository(unittest.TestCase):
    def setUp(self):
        model.Data.memories = {}
        model.Data.next_id = 1

    def test_add_gloss1(self):
        source = Source("spam.xml", GLOSS_1)
        repo = repository.Repository("memory")
        repo.add_repo(source)
        # 10 records plus the memory
        assert len(model.Data.memories[1].mem["records"]) == 10, len(model.Data.memories[1].mem["records"])

    def test_add_mem1(self):
        text = MEM_1

        source = Source("egg.xml", text)
        repo = repository.Repository("memory")
        repo.add_repo(source)

        records = model.Data.memories[1].mem["records"]
        assert len(records) == 1, records
        record = list(records.values())[0]
        assert record.id == 1, record




@pytest.mark.legacy_port  # step 08: Felix XML download
class TestSetIsMemory(unittest.TestCase):
    def test_mem(self):
        item = model.TranslationMemory(dict(memtype="m", records={}))
        context = {}
        repository.set_is_memory(item, context)
        assert context["is_memory"] == "true", context

    def test_gloss(self):
        item = model.TranslationMemory(dict(memtype="g", records={}))
        context = {}
        repository.set_is_memory(item, context)
        assert context["is_memory"] == "false", context


@pytest.mark.legacy_port  # step 08: Felix XML download
class TestCreateDownloadFile(unittest.TestCase):
    def setUp(self):

        mem = model.Memory("TestCreateDownloadFile", "m")
        mem.id = 1
        mem.records = []
        self.mem = model.TranslationMemory(model.mem2d(mem))

        repository.cherrypy.session = {}

    def test_empty(self):
        text = repository.create_download_file(self.mem)
        context = dict(version=model.VERSION,
                       created_on=self.mem.mem["created_on"])

        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>0</num_records>
<locked>false</locked>
<is_memory>true</is_memory>
</head>
<records>
</records>
</memory>

""" % context

        for a, e in zip(text.splitlines(), expected.splitlines()):
            assert a == e, (a, e)

    def test_one_record(self):
        source = "English"
        trans = "日本語"
        key = (source, trans)
        mem = self.mem.mem
        mem["records"][key] = model.MemoryRecord(source=source,
                                    trans=trans,
                                    id=1,
                                    context="日本語",
                                    date_created=mem["created_on"],
                                    last_modified=mem["created_on"],
                                    reliability=5,
                                    validated=True,
                                    ref_count=10
                                    )
        context = dict(version=model.VERSION,
                       created_on=mem["created_on"],
                       rec_date=mem["created_on"].strftime("%Y/%m/%d %H:%M:%S"))

        text = repository.create_download_file(self.mem)

        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>1</num_records>
<locked>false</locked>
<is_memory>true</is_memory>
</head>
<records>
    <record>
        <id>1</id>
        <source><![CDATA[English]]></source>
        <trans><![CDATA[日本語]]></trans>
        <context><![CDATA[日本語]]></context>
        <date_created>%(rec_date)s</date_created>
        <last_modified>%(rec_date)s</last_modified>
        <reliability>5</reliability>
        <validated>true</validated>
        <ref_count>10</ref_count>
    </record>
</records>
</memory>

""" % context

        for a, e in zip(text.splitlines(), expected.splitlines()):
            assert a == e, (a.decode("utf-8"), e.decode("utf-8"))

    def test_string_true(self):
        source = "English"
        trans = "日本語"
        key = (source, trans)
        mem = self.mem.mem
        self.mem.mem["records"][key] = model.MemoryRecord(source=source,
                                        trans=trans,
                                        id=1,
                                        context="日本語",
                                        date_created=mem["created_on"],
                                        last_modified=mem["created_on"],
                                        reliability=5,
                                        validated="False",
                                        ref_count=10
                                        )
        context = dict(version=model.VERSION,
                       created_on=mem["created_on"],
                       rec_date=mem["created_on"].strftime("%Y/%m/%d %H:%M:%S"))

        text = repository.create_download_file(self.mem)

        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>1</num_records>
<locked>false</locked>
<is_memory>true</is_memory>
</head>
<records>
    <record>
        <id>1</id>
        <source><![CDATA[English]]></source>
        <trans><![CDATA[日本語]]></trans>
        <context><![CDATA[日本語]]></context>
        <date_created>%(rec_date)s</date_created>
        <last_modified>%(rec_date)s</last_modified>
        <reliability>5</reliability>
        <validated>false</validated>
        <ref_count>10</ref_count>
    </record>
</records>
</memory>

""" % context

        for a, e in zip(text.splitlines(), expected.splitlines()):
            assert a == e, (a.decode("utf-8"), e.decode("utf-8"))


    def test_string_date(self):
        source = "English"
        trans = "日本語"
        key = (source, trans)
        mem = self.mem.mem
        mem["records"][key] = model.MemoryRecord(source=source,
                                        trans=trans,
                                        id=1,
                                        context="日本語",
                                        date_created="2009/01/01 01:01:01",
                                        last_modified="2009/02/02 02:02:02",
                                        reliability=5,
                                        validated=True,
                                        ref_count=10
                                        )
        context = dict(version=model.VERSION,
                       created_on=mem["created_on"])

        text = repository.create_download_file(self.mem)

        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>1</num_records>
<locked>false</locked>
<is_memory>true</is_memory>
</head>
<records>
    <record>
        <id>1</id>
        <source><![CDATA[English]]></source>
        <trans><![CDATA[日本語]]></trans>
        <context><![CDATA[日本語]]></context>
        <date_created>2009/01/01 01:01:01</date_created>
        <last_modified>2009/02/02 02:02:02</last_modified>
        <reliability>5</reliability>
        <validated>true</validated>
        <ref_count>10</ref_count>
    </record>
</records>
</memory>

""" % context

        for a, e in zip(text.splitlines(), expected.splitlines()):
            assert a == e, (a.decode("utf-8"), e.decode("utf-8"))


    def test_empty_gloss(self):
        self.mem.mem["memtype"] = "g"
        text = repository.create_download_file(self.mem)
        context = dict(version=model.VERSION,
                       created_on=self.mem.mem["created_on"])

        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>0</num_records>
<locked>false</locked>
<is_memory>false</is_memory>
</head>
<records>
</records>
</memory>

""" % context

        for a, e in zip(text.splitlines(), expected.splitlines()):
            assert a == e, (a, e)


class TestCreateMemoryConfig1:
    """2.x ``Repository.create_memory`` is ``Store.create_memory``. The per-memory
    ``normalize_*`` copies of the preferences are gone (normalization is a store setting)."""

    @pytest.fixture(autouse=True)
    def _mem(self, store):
        data = dict(name="foo.xml",
                  memtype="m",
                  creator="spam",
                  created_on="2008-01-01T01:01:01Z",
                  source_language="Japanese",
                  target_language="English",
                  spammy_param="beans beans spam and egg")
        self.mem = store.create_memory(data)

    def test_creator(self):
        assert self.mem.creator == "spam", self.mem
    def test_created_on(self):

        t = self.mem.created_on

        assert t.year == 2008, t
        assert t.month == 1, t
        assert t.day == 1, t
        assert t.hour == 1, t
        assert t.minute == 1, t
        assert t.second == 1, t

    def test_source_language(self):
        assert self.mem.source_language == "Japanese", self.mem
    def test_target_language(self):
        assert self.mem.target_language == "English", self.mem
    def test_memtype(self):
        assert self.mem.memtype == "m", self.mem

class TestCreateMemoryConfig2:
    @pytest.fixture(autouse=True)
    def _mem(self, store):
        data = dict(name="foo.xml",
                  memtype="g",
                  creator="parrot",
                  source_language="Danish",
                  target_language="Welsh",
                  notes="this is a note",
                  spammy_param="nailed to the perch")
        self.mem = store.create_memory(data)

    def test_creator(self):
        assert self.mem.creator == "parrot", self.mem
    def test_created_on(self):
        now = datetime.datetime.now(UTC)
        assert abs(now - self.mem.created_on) < datetime.timedelta(minutes=1), self.mem
    def test_source_language(self):
        assert self.mem.source_language == "Danish", self.mem
    def test_target_language(self):
        assert self.mem.target_language == "Welsh", self.mem
    def test_notes(self):
        assert self.mem.notes == "this is a note", self.mem
    def test_memtype(self):
        assert self.mem.memtype == "g", self.mem


class RepoTester(unittest.TestCase):

    def setUp(self):
        cherrybase.cherrypy = repository.cherrypy = fake_cherrypy.FakeCherryPy()
        self.repo = self.classtype()
        self.renderer = fake_cherrypy.FakeRenderer()
        self.old_render = repository.render
        repository.render = self.renderer.render

        self.mem = utils.init_db("RepoTester", self.memtype)

    def tearDown(self):
        repository.cherrypy.session = {}
        cherrybase.cherrypy.session = {}
        repository.render = self.old_render

    def adduser(self, name, password, confirm, role="user"):
        user = model.User(name, password, confirm, role)
        userid = model.get_next_userid()
        user.id = userid
        model.Data.users[userid] = model.user2d(user)
        return model.Data.users[userid]

    def add_record(self, source, trans, **kwds):
        rec = model.MemoryRecord(source, trans, **kwds)
        if "last_modified" not in kwds:
            rec.last_modified=datetime.datetime.now()
        mem = model.Data.memories[1]
        rec.memory_id = mem.mem["id"]
        mem.add_record(rec)
        return rec


@pytest.mark.legacy_port  # step 05: the merge page
class TestMerge(RepoTester):
    memtype = "m"
    classtype = repository.Memories

    def test_has_privs(self):
        self.repo.merge("1")
        assert self.renderer.page == "merge.html", self.renderer.page

    @raises(fake_cherrypy.FakeCherryPy.HTTPRedirect)
    def test_memory_missing(self):
        self.repo.merge("11")

@pytest.mark.legacy_port  # step 05: memory pages (step 08: downloads)
class TestMemories(RepoTester):
    memtype = "m"
    classtype = repository.Memories

    @raises(fake_cherrypy.FakeCherryPy.HTTPRedirect)
    def test_edit_not_admin(self):
        self.repo.edit("1")

    def test_searchdownload_empty(self):
        repository.render = self.old_render
        content = self.repo.searchdownload("1", ["does not exist"])

        headers = repository.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        print(content)
        tree = objectify.parse(StringIO.StringIO(content))
        root = tree.getroot()

        mem = model.Data.memories[1].mem
        assert root.head.creator.text == "Ryan-PC", root.head.creator.text
        assert root.head.creation_tool.text == "MemoryServes", root.head.creation_tool.text
        assert root.head.creation_tool_version.text == model.VERSION, root.head.creation_tool_version.text
        assert root.head.num_records.text == "0", root.head.num_records.text
        assert root.head.locked.text == "false", root.head.locked.text
        assert root.head.is_memory.text == "true", root.head.is_memory.text
        assert root.records.getchildren() == [], root.records


    def test_searchdownload_two_records_one_match(self):
        repository.render = self.old_render

        records = model.Data.memories[1].mem["records"]
        records[model.MAKE_KEY(dict(source="xxx", trans="uuu"))] = model.MemoryRecord(source="xxx",
                                         trans="yyy",
                                         id=1)
        records[model.MAKE_KEY(dict(source="aaa", trans="bbb"))] = model.MemoryRecord(source="aaa",
                                         trans="bbb",
                                         id=2)

        content = self.repo.searchdownload("1", ["xxx"])

        headers = repository.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        tree = objectify.parse(StringIO.StringIO(content))
        root = tree.getroot()

        assert root.head.creator.text == "Ryan-PC", root.head.creator.text
        assert len(root.records) == 1, root.records


    def test_edit(self):
        adminuser = self.adduser("George", "admin", "secret")
        cherrybase.cherrypy.session["user"] = adminuser

        self.repo.edit("1")

        del cherrybase.cherrypy.session["user"]
        assert self.renderer.page == "edit_repo.html", self.renderer.page

    def test_browse(self):

        self.repo.browse("1", "1")

        assert self.renderer.page == "browse.html", self.renderer.page
        assert self.renderer.context["records"] == [], self.renderer.context

    def test_browse_with_records(self):
        mem = model.Data.memories[1].mem
        rec1 = model.MemoryRecord("foo", "bar")
        mem["records"][(rec1.source, rec1.trans)] = rec1

        self.repo.browse("1", "1")
        assert self.renderer.page == "browse.html", self.renderer.page
        assert self.renderer.context["records"] == [rec1], self.renderer.context

    def test_search_with_records(self):
        mem = model.Data.memories[1].mem
        rec1 = model.MemoryRecord("foo", "bar")
        mem["records"][(rec1.source, rec1.trans)] = rec1

        self.repo.search("1", "1", "foo")
        assert self.renderer.page == "search/search.html", self.renderer.page
        assert self.renderer.context["records"] == [rec1], self.renderer.context

    def test_view(self):

        self.repo.view("1")

        assert self.renderer.page == "view.html", self.renderer.page

    def test_view_doesnt_exist(self):

        try:
            self.repo.view("2")
        except fake_cherrypy.FakeCherryPy.HTTPRedirect as details:
            assert details.dest == "/memories/", details.dest
        else:
            assert False, "Should have thrown"

        message = repository.cherrypy.session["msgs"][0]
        assert "Memory with id 2 not found" in message, message
        assert '<div class="ui-state-error ui-corner-all"' in message, message

    def test_index(self):

        self.repo.index()

        assert self.renderer.page == "memories/index.html", self.renderer.page

    def test_create(self):

        self.repo.create()

        assert self.renderer.page == "create_repo.html", self.renderer.page

    def test_delete_not_admin(self):
        try:
            self.repo.delete("1")
        except fake_cherrypy.FakeCherryPy.HTTPRedirect as details:
            assert details.dest == "/memories/view/1", details.dest
        else:
            assert False, "Should have thrown"

        expected = " ".join("""<div class="error">
                                 You must be an admin to delete memories.
                                 </div>""".split())
        actual = " ".join(repository.cherrypy.session["msgs"][0].split())
        assert expected == actual, (expected, actual)

    def test_delete(self):
        adminuser = self.adduser("George", "admin", "secret")
        cherrybase.cherrypy.session["user"] = adminuser

        try:
            self.repo.delete("1")
        except fake_cherrypy.FakeCherryPy.HTTPRedirect as details:
            assert details.dest == "/memories/", details.dest
        else:
            assert False, "Should have thrown"

        log = model.Data.log[-1]
        assert log["message"] == "Deleted memory RepoTester", log
        assert log["severity"] == "info", log
        assert log["user"] == "George", log

        expected = " ".join("""<div class="success">
                                 Deleted memory RepoTester (id: 1)
                                 </div>""".split())
        actual = " ".join(repository.cherrypy.session["msgs"][0].split())
        assert expected == actual, (expected, actual)

    def test_submittmx_default(self):

        self.repo.submittmx(str(self.mem.id), "Default", "Japanese")
        assert self.renderer.page == "download_tmx.html", self.renderer.page

    def test_submittmx(self):

        self.repo.submittmx(str(self.mem.id), "English", "Japanese")

        headers = repository.cherrypy.response.headers
        assert headers['filename'] == 'application/xml', headers
        disp =  'attachment; filename=RepoTester.tmx'
        assert headers['Content-Disposition'] == disp, headers


    def test_submitedit(self):

        try:
            self.repo.submitedit(str(self.mem.id), name="FRANK", creator="GOD")
        except fake_cherrypy.FakeCherryPy.HTTPRedirect as details:
            assert details.dest == "/memories/view/%s" % self.mem.id, details.dest
        else:
            assert False, "Should have thrown"

        cherrybase.cherrypy.session = {}

        mem = model.Data.memories[1].mem
        assert mem["name"] == "FRANK", mem
        assert mem["creator"] == "GOD", mem


    def test_submitcreate(self):

        info = dict(name="SUBMITCREATE",
                 client="TEST",
                 source_language="SOURCE_TEST",
                 target_language="TARGET_TEST",
                 notes="NOTES")

        model.Data.memories[500] = {}

        try:
            self.repo.submitcreate(**info)
        except fake_cherrypy.FakeCherryPy.HTTPRedirect as details:
            assert details.dest == "/memories/view/501", details.dest
        else:
            assert False, "Should have thrown"

        assert 501 in model.Data.memories, list(model.Data.memories.keys())

        expected = " ".join("""<div class="success">
                                 Created memory SUBMITCREATE
                                 </div>""".split())
        actual = " ".join(repository.cherrypy.session["msgs"][0].split())
        assert expected == actual, (expected, actual)

        cherrybase.cherrypy.session = {}

        mem = model.Data.memories[501].mem
        assert mem["name"] == "SUBMITCREATE", mem
        assert mem["client"] == "TEST", mem
        assert mem["source_language"] == "SOURCE_TEST", mem
        assert mem["target_language"] == "TARGET_TEST", mem
        assert mem["notes"] == "NOTES", mem
        assert mem["id"] == 501, mem

    def test_add(self):
        self.repo.add()

        assert self.renderer.page == "memories/add.html", self.renderer.page
        context = self.renderer.context
        assert context["title"] == "Memory Serves :: Memories :: Add New", context

    def test_add_bad_mem(self):
        self.repo.add("foo")

        assert self.renderer.page == "memories/add.html", self.renderer.page
        context = self.renderer.context
        assert context["title"] == "Memory Serves :: Memories :: Add New", context
        assert "Failed to add memory: 'str' object has no attribute 'filename'" in context["msg"], context

    def test_add_with_mem(self):
        text = MEM_EMPTY

        source = Source("egg.xml", text)
        self.repo.add(source)

        assert self.renderer.page == "memories/add.html", self.renderer.page
        context = self.renderer.context
        assert context["title"] == "Memory Serves :: Memories :: Add New", context
        assert "egg.xml" in context["msg"], context

    def test_search_help(self):
        self.repo.search_help()

        assert self.renderer.page == "search/help.html", self.renderer.page
        context = self.renderer.context
        assert context["title"] == "Search Help :: Memory Serves", context

    def test_replace(self):
        self.repo.replace("1")

        assert self.renderer.page == "search/replace.html", self.renderer.page
        context = self.renderer.context
        assert context["replacefrom"] == "", context

    def test_replace_queryfilters(self):
        self.repo.replace("1", ["foo"])

        assert self.renderer.page == "search/replace.html", self.renderer.page
        context = self.renderer.context
        assert context["queryfilters"] == [{'removelink': '', 'term': 'foo'}], context["queryfilters"]

@pytest.mark.legacy_port  # step 08: Felix XML download
class TestDownload(RepoTester):

    memtype = "m"
    classtype = repository.Memories

    def setUp(self):
        RepoTester.setUp(self)

        mem = model.Memory("TestDownload", "m")
        mem.id = 1
        model.Data.memories[1] = model.TranslationMemory(model.mem2d(mem))
        repository.render = self.old_render

    def test_empty(self):
        content = self.repo.download("1")

        headers = repository.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        mem = model.Data.memories[1].mem
        context = dict(version=model.VERSION,
                       created_on=mem["created_on"])
        expected = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE memory >
<!-- Created by MemoryServes v %(version)s -->
<memory>
<head>
<creator>Ryan</creator>
<created_on>%(created_on)s</created_on>
<creation_tool>MemoryServes</creation_tool>
<creation_tool_version>%(version)s</creation_tool_version>
<num_records>0</num_records>
<locked>false</locked>
<is_memory>true</is_memory>
</head>
<records>
</records>
</memory>""" % context

        for e, a in zip(expected.splitlines(), content.splitlines()):
            assert e == a, (e, a)

@pytest.mark.legacy_port  # step 08: TMX download
class TestDownloadTmx(RepoTester):

    memtype = "m"
    classtype = repository.Memories

    def setUp(self):
        RepoTester.setUp(self)

        mem = model.Memory("TestDownload", "m")
        mem.id = 1
        model.Data.memories[1] = model.TranslationMemory(model.mem2d(mem))
        repository.render = self.old_render

    def test_no_langs(self):
        repository.render = self.old_render
        content = self.repo.download_tmx("1")

        assert """<td><label for="target">Translation Language</label></td>""" in content, content


    def test_empty(self):
        mem = model.Data.memories[1].mem
        mem["source_language"] = "EN"
        mem["target_language"] = "JA"

        content = self.repo.download_tmx("1")
        print(content)

        headers = repository.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        context = dict(version=model.VERSION,
                       created_on=mem["created_on"])
        expected = """<?xml version='1.0' encoding='utf-8'?>
<tmx version="1.4">
  <header creationtoolversion="1.0.0" datatype="html" segtype="sentence" adminlang="EN-US" srclang="EN" o-tmf="Felix" creationtool="Felix"/>
  <body/>
</tmx>
""" % context

        for e, a in zip(expected.splitlines(), content.splitlines()):
            assert e == a, (e, a)


@pytest.mark.legacy_port  # step 05: glossary pages
class TestGlossaries(RepoTester):
    memtype = "g"
    classtype = repository.Glossaries

    def test_browse(self):

        self.repo.browse("1", "1")

        assert self.renderer.page == "browse.html", self.renderer.page

    def test_view(self):

        self.repo.view("1")

        assert self.renderer.page == "view.html", self.renderer.page

    def test_index(self):

        self.repo.index()

        assert self.renderer.page == "glossaries/index.html", self.renderer.page


    def test_add(self):
        self.repo.add()

        assert self.renderer.page == "glossaries/add.html", self.renderer.page
        context = self.renderer.context
        assert context["title"] == "Memory Serves :: Glossaries :: Add New", context

    def test_create_add_msg(self):
        item = dict(name="foo",
                    memtype="g",
                    id=1)
        head = dict(a=1, b=2, c=3)
        message = self.repo.create_add_msg(item, head)
        assert "Added" in message, message


@pytest.mark.legacy_port  # step 05: merging an uploaded Felix memory file
class TestMergeUpload(RepoTester):
    memtype = "m"
    classtype = repository.Memories

    def test_add_mem1(self):
        text = MEM_1

        source = Source("egg.xml", text)
        repo = repository.Repository("memory")
        repo.title_string = "foo"
        self.add_record("foo", "bar")

        try:
            repo.submitmerge("1", source)
        except:
            pass
        else:
            assert False, "Failed to redirect after merge"

        records = model.Data.memories[1].mem["records"]
        assert len(records) == 2, records


@pytest.mark.legacy_port  # step 08: TMX download
class TestMakeTmx(RepoTester):
    memtype = "m"
    classtype = repository.Memories

    def test_simple(self):
        item = dict(name="foo",
                    source_language="Japanese",
                    target_language="English",
                    records={})

        content = self.repo.make_tmx_download(item)
        assert content, content

    def test_two_records(self):
        rec1 = model.MemoryRecord("rec1", "rec1")
        rec2 = model.MemoryRecord("rec2", "rec2")
        records = dict(((r.source, r.trans),r) for r in (rec1, rec2))
        item = dict(name="foo",
                    source_language="Japanese",
                    target_language="English",
                    records=records)

        content = self.repo.make_tmx_download(item)

        memory = objectify.fromstring(content)
        assert len(memory.body.tu) == 2, memory.body.tu

    def test_headers(self):

        item = dict(name="foo",
                    source_language="Japanese",
                    target_language="English",
                    records={})

        content = self.repo.make_tmx_download(item)

        headers = repository.cherrypy.response.headers
        assert headers['filename'] == 'application/xml', headers
        disp =  'attachment; filename=foo.tmx'
        assert headers['Content-Disposition'] == disp, headers

    #def test_japanese_name(self):
    #    item = dict(name=u"日本語",
    #                source_language=u"Japanese",
    #                target_language=u"English",
    #                records={})
    #
    #    content = self.repo.make_tmx_download(item)
    #    assert content


class TestReflectOneTrans:
    """2.x ``reflect_one_trans`` switched ``model.MAKE_KEY``; the key now follows the store
    setting ``one_trans_per_source``."""

    def test_True(self, store):
        mem = store.create_memory(dict(name="m", memtype="m"))
        store.set_setting("one_trans_per_source", True)
        first, _ = store.upsert_record(mem.id, dict(source="s", trans="t1"))
        second, created = store.upsert_record(mem.id, dict(source="s", trans="t2"))
        assert not created and second.id == first.id, second

    def test_False(self, store):
        mem = store.create_memory(dict(name="m", memtype="m"))
        store.set_setting("one_trans_per_source", True)
        store.set_setting("one_trans_per_source", False)
        first, _ = store.upsert_record(mem.id, dict(source="s", trans="t1"))
        second, created = store.upsert_record(mem.id, dict(source="s", trans="t2"))
        assert created and second.id != first.id, second


class TestMemoryReplace:
    """2.x ``Repository.replace_find``/``replace_replace``/``replace_all``, data side."""

    @pytest.fixture(autouse=True)
    def _store(self, store):
        self.store = store
        self.mem = store.create_memory(dict(name="RepoTester", memtype="m"))
        self.other = store.create_memory(dict(name="Other", memtype="m"))
        store.upsert_record(self.other.id, dict(source="foo", trans="other memory"))

    def add_record(self, source, trans, **kwds):
        return self.store.upsert_record(self.mem.id, dict(source=source, trans=trans, **kwds))[0]

    def records(self):
        return [(r.source, r.trans) for r in self.store.list_records(self.mem.id, 0, 100)]

    def test_replace_find(self):
        rec = self.add_record("foo", "bar")
        hit = search_3.replace_find(self.store, self.mem.id, "source:*", "XXX", [])

        assert hit.result.source == "XXX", hit.result.source
        assert hit.result.trans == "bar", hit.result.trans
        assert search_3.store_normalizer(self.store)(hit.result.source) == "xxx", hit.result
        assert hit.result.id == rec.id, hit.result.id
        assert hit.found == rec, hit.found

    def test_replace_find_with_queryfilters(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("foo", "spam")
        hit = search_3.replace_find(self.store, self.mem.id, "source:*", "XXX", ["trans:spam"])

        assert hit.result.source == "XXX", hit.result.source
        assert hit.result.trans == "spam", hit.result.trans
        assert hit.result.id == rec2.id, hit.result.id
        assert hit.found == rec2, hit.found

    def test_replace_replace(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("spam", "egg")
        stored, duplicate = search_3.replace_record(self.store, self.mem.id, rec2.id, "source:*", "XXX")

        assert not duplicate
        assert self.records() == [("foo", "bar"), ("XXX", "egg")], self.records()
        assert stored.id == rec2.id, stored

    def test_replace_replace_to_dup(self):
        self.add_record("XXX", "bar")
        rec2 = self.add_record("spam", "bar")
        stored, duplicate = search_3.replace_record(self.store, self.mem.id, rec2.id, "source:spam", "XXX")

        assert duplicate  # 2.x: "There was another record with the same information."
        assert self.records() == [("XXX", "bar")], self.records()
        assert stored.id == rec2.id, stored

    def test_replace_replace_to_dup_one_trans(self):
        self.store.set_setting("one_trans_per_source", True)
        self.add_record("XXX", "bar")
        rec2 = self.add_record("spam", "other")
        stored, duplicate = search_3.replace_record(self.store, self.mem.id, rec2.id, "source:spam", "XXX")

        assert duplicate
        assert self.records() == [("XXX", "other")], self.records()

    def test_replace_replace_no_mem(self):
        rec = self.add_record("foo", "bar")
        assert search_3.replace_record(self.store, self.mem.id + 100, rec.id, "source:*", "XXX") is None

    def test_replace_replace_not_found(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("spam", "egg")
        assert search_3.replace_record(self.store, self.mem.id, rec2.id + 100, "source:*", "XXX") is None

    def test_replace_all(self):
        self.add_record("foo", "bar")
        self.add_record("spam", "egg")
        assert search_3.replace_all(self.store, self.mem.id, "source:*", "XXX", []) == 2
        assert self.records() == [("XXX", "bar"), ("XXX", "egg")], self.records()
        assert self.store.list_records(self.other.id, 0, 10)[0].source == "foo"

    def test_replace_all_with_queryfilters(self):
        self.add_record("foo", "bar")
        self.add_record("foo", "spam")
        assert search_3.replace_all(self.store, self.mem.id, "source:*", "XXX", ["trans:spam"]) == 1
        assert self.records() == [("foo", "bar"), ("XXX", "spam")], self.records()

    def test_replace_all_into_one_key(self):
        self.add_record("a", "t")
        self.add_record("b", "t")
        assert search_3.replace_all(self.store, self.mem.id, "source:*", "XXX", []) == 2
        assert self.records() == [("XXX", "t")], self.records()

    def test_replace_delete(self):
        self.add_record("foo", "bar")
        self.add_record("foo", "spam")
        assert search_3.replace_all(self.store, self.mem.id, "source:foo", "action:delete", []) == 2
        assert self.records() == [], self.records()
        assert self.store.memory_size(self.other.id) == 1
