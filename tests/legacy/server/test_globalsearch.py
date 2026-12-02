#encoding: UTF8
#!/usr/bin/env python
"""
2.x global search tests, ported to memoryserves.search on a store (step 03).

``GlobalSearch.index`` is now ``search.search_records(store, None, queryfilters)`` and the
global replace handlers are ``search.replace_find``/``replace_record``/``replace_all`` with
``memory_id=None``. The pages themselves (templates, links, the search-results download) are
steps 05 and 08, and those tests stay marked ``legacy_port``. Deleted tests are listed in the
step 03 execution record.
"""

import unittest
import datetime
import io as StringIO

from lxml import objectify
import pytest

from .. import fake_cherrypy
from memoryserves import search
from memoryserves_2x import globalsearch as gs
from memoryserves_2x import model as model_2x
from memoryserves_2x import cherrybase

UTC = datetime.timezone.utc


def _utc(value):
    if isinstance(value, datetime.datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


@pytest.mark.legacy_port  # steps 05 and 08: the global search pages and download
class TestGlobalSearchPage(unittest.TestCase):
    def setUp(self):
        cherrybase.cherrypy = gs.cherrypy = fake_cherrypy.FakeCherryPy()

        self.repo = gs.GlobalSearch()

        self.renderer = fake_cherrypy.FakeRenderer()
        self.old_render = gs.render
        gs.render = self.renderer.render

        mem = model_2x.Memory("test", "m")
        mem.id = 1
        self.mem = model_2x.TranslationMemory(model_2x.mem2d(mem))
        assert self.mem.mem["id"] == 1, self.mem.mem
        model_2x.Data.memories[1] = self.mem

    def tearDown(self):
        gs.cherrypy.session = {}
        cherrybase.cherrypy.session = {}
        gs.render = self.old_render

    def add_record(self, source, trans, **kwds):
        rec = model_2x.Record(source, trans, **kwds)
        if "last_modified" not in kwds:
            rec.last_modified=datetime.datetime.now()
        mem = model_2x.Data.memories[1]
        rec.memory_id = mem.mem["id"]
        mem.add_record(rec)
        return rec


    def test_searchdownload_empty(self):
        gs.render = self.old_render
        content = self.repo.download(["does not exist"])

        headers = gs.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        tree = objectify.parse(StringIO.StringIO(content))
        root = tree.getroot()

        mem = model_2x.Data.memories[1].mem
        assert root.head.creator.text == "Ryan-PC", root.head.creator.text
        assert root.head.created_on.text == str(mem["created_on"]), root.head.created_on.text
        assert root.head.creation_tool.text == "MemoryServes", root.head.creation_tool.text
        assert root.head.creation_tool_version.text == model_2x.VERSION, root.head.creation_tool_version.text
        assert root.head.num_records.text == "0", root.head.num_records.text
        assert root.head.locked.text == "false", root.head.locked.text
        assert root.head.is_memory.text == "true", root.head.is_memory.text
        print(dir(root.records))
        assert root.records.getchildren() == [], root.records


    def test_search_download_two_records_one_match(self):
        gs.render = self.old_render

        rec1 = self.add_record("xxx", "yyy")
        rec2 = self.add_record("aaa", "bbb")
        rec2.id = 2

        content = self.repo.download(["xxx"])

        headers = gs.cherrypy.response.headers
        assert headers['Content-Type'] == 'application/xml', headers
        assert headers['Content-Length'] == len(content), headers

        tree = objectify.parse(StringIO.StringIO(content))
        root = tree.getroot()

        assert root.head.creator.text == "Ryan-PC", root.head.creator.text
        assert len(root.records) == 1, root.records


    def test_search_help(self):

        self.repo.search_help()

        assert self.renderer.page == "search/help.html", self.renderer.page

    ##############
    # index
    ##############

    def test_string_qf_to_list(self):
        self.repo.index("1", "spam", "egg")

        queryfilters = self.renderer.context["queryfilters"]
        expected = [{'removelink': '?queryfilters=spam', 'term': 'egg'}, {'removelink': '?queryfilters=egg', 'term': 'spam'}]
        assert queryfilters == expected, queryfilters
        assert isinstance(queryfilters[0], dict), queryfilters

    def test_empty_string(self):
        self.add_record("spam", "egg")
        self.repo.index("1", "")

        assert self.renderer.page == "search/globalsearch.html", self.renderer.page
        assert self.renderer.context["records"] == [], self.renderer.context


    def test_replace(self):
        self.repo.replace("1")

        assert self.renderer.page == "search/globalreplace.html", self.renderer.page
        context = self.renderer.context
        assert context["replacefrom"] == "", context

    def test_replace_queryfilters(self):
        self.repo.replace(["foo"])

        assert self.renderer.page == "search/globalreplace.html", self.renderer.page
        context = self.renderer.context
        assert context["queryfilters"] == [{'removelink': '', 'term': 'foo'}], context["queryfilters"]


class StoreTester:
    @pytest.fixture(autouse=True)
    def _store(self, store):
        self.store = store
        self.mem = store.create_memory(dict(name="test", memtype="m"))

    def add_record(self, source, trans, **kwds):
        kwds = {k: _utc(v) for k, v in kwds.items()}
        rec, _ = self.store.upsert_record(self.mem.id, dict(source=source, trans=trans, **kwds))
        return rec

    def search(self, tofind, queryfilters=None):
        return search.search_records(self.store, None, search.get_queryfilters(tofind, queryfilters))


class TestGlobalSearch(StoreTester):

    # source
    def test_source_yes(self):
        record = self.add_record("spam", "egg")
        records = self.search("source:spam")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_source_yes_3_words(self):
        record = self.add_record("spam and eggs", "egg")
        records = self.search("source:spam and eggs")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_source_no(self):
        record = self.add_record("spam", "egg")
        records = self.search("source:egg")
        assert records == [], records

    # trans
    def test_trans_yes(self):
        record = self.add_record("spam", "egg")
        records = self.search("trans:egg")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_trans_no(self):
        record = self.add_record("spam", "egg")
        records = self.search("trans:spam")
        assert records == [], records

    # context
    def test_context_yes(self):
        record = self.add_record("spam", "egg", context="I heart foo baby!")
        records = self.search("context:foo")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.context == record.context, (actual, record)

    def test_context_no(self):
        record = self.add_record("spam", "egg", context="I heart bar baby!")
        records = self.search("context:spam")
        assert records == [], records

    # created-by
    def test_created_by_yes(self):
        record = self.add_record("spam", "egg", created_by="I heart foo baby!")
        records = self.search("created-by:foo")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.created_by == record.created_by, (actual, record)

    def test_created_by_no(self):
        record = self.add_record("spam", "egg", created_by="I heart bar baby!")
        records = self.search("created-by:spam")
        assert records == [], records

    # created-before
    def test_created_before_yes(self):
        record1 = self.add_record("spam", "egg", date_created=datetime.datetime(2007, 1, 1))
        record2 = self.add_record("foo", "bar", date_created=datetime.datetime(2009, 1, 1))
        records = self.search("created-before:2008-10-1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record1.source, (actual, record1)
        assert actual.trans == record1.trans, (actual, record1)
        assert actual.date_created == record1.date_created, (actual, record1)

    def test_created_before_yes_slashes(self):
        record1 = self.add_record("spam", "egg", date_created=datetime.datetime(2007, 1, 1))
        records = self.search("created-before:2008/10/1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record1.source, (actual, record1)
        assert actual.trans == record1.trans, (actual, record1)
        assert actual.date_created == record1.date_created, (actual, record1)

    def test_created_before_no(self):
        self.add_record("foo", "bar", date_created=datetime.datetime(2009, 1, 1))
        records = self.search("created-before:2008-10-1")
        assert records == [], records

    # created-after
    def test_created_after_yes(self):
        record1 = self.add_record("spam", "egg", date_created=datetime.datetime(2007, 1, 1))
        record2 = self.add_record("foo", "bar", date_created=datetime.datetime(2009, 1, 1))
        records = self.search("created-after:2008-10-1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record2.source, (actual, record2)
        assert actual.trans == record2.trans, (actual, record2)
        assert actual.date_created == record2.date_created, (actual, record2)

    def test_created_after_no(self):
        self.add_record("foo", "bar", date_created=datetime.datetime(2007, 1, 1))
        records = self.search("created-after:2008-10-1")
        assert records == [], records

    # modified-by
    def test_modified_by_yes(self):
        record = self.add_record("spam", "egg", modified_by="I heart foo baby!")
        records = self.search("modified-by:foo")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.modified_by == record.modified_by, (actual, record)

    def test_modified_by_no(self):
        record = self.add_record("spam", "egg", modified_by="I heart bar baby!")
        records = self.search("modified-by:spam")
        assert records == [], records

    # modified-before
    def test_modified_before_yes(self):
        record1 = self.add_record("spam", "egg", last_modified=datetime.datetime(2007, 1, 1))
        record2 = self.add_record("foo", "bar", last_modified=datetime.datetime(2009, 1, 1))
        records = self.search("modified-before:2008-10-1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record1.source, (actual, record1)
        assert actual.trans == record1.trans, (actual, record1)
        assert actual.last_modified == record1.last_modified, (actual, record1)

    def test_modified_before_yes_slashes(self):
        record1 = self.add_record("spam", "egg", last_modified=datetime.datetime(2007, 1, 1))
        records = self.search("modified-before:2008/10/1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record1.source, (actual, record1)
        assert actual.trans == record1.trans, (actual, record1)
        assert actual.last_modified == record1.last_modified, (actual, record1)

    def test_modified_before_no(self):
        self.add_record("foo", "bar", last_modified=datetime.datetime(2009, 1, 1))
        records = self.search("modified-before:2008-10-1")
        assert records == [], records

    # modified-after
    def test_modified_after_yes(self):
        record1 = self.add_record("spam", "egg", last_modified=datetime.datetime(2007, 1, 1))
        record2 = self.add_record("foo", "bar", last_modified=datetime.datetime(2009, 1, 1))
        records = self.search("modified-after:2008-10-1")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record2.source, (actual, record2)
        assert actual.trans == record2.trans, (actual, record2)
        assert actual.last_modified == record2.last_modified, (actual, record2)

    def test_modified_after_no(self):
        rec = self.add_record("foo", "bar", last_modified=datetime.datetime(2007, 1, 1))
        records = self.search("modified-after:2008-10-1")
        assert records == [], records

    # reliability
    def test_reliability_yes(self):
        record = self.add_record("spam", "egg", reliability=4)
        records = self.search("reliability:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.reliability == record.reliability, (actual, record)

    def test_reliability_no(self):
        record = self.add_record("spam", "egg", reliability=1)
        records = self.search("reliability:4")
        assert records == [], records

    # reliability-gt
    def test_reliability_gt_yes(self):
        record = self.add_record("spam", "egg", reliability=5)
        records = self.search("reliability-gt:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.reliability == record.reliability, (actual, record)

    def test_reliability_gt_no(self):
        record = self.add_record("spam", "egg", reliability=4)
        records = self.search("reliability-gt:4")
        assert records == [], records

    # reliability-gte
    def test_reliability_gte_yes(self):
        record = self.add_record("spam", "egg", reliability=5)
        records = self.search("reliability-gte:5")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.reliability == record.reliability, (actual, record)

    def test_reliability_gte_no(self):
        record = self.add_record("spam", "egg", reliability=3)
        records = self.search("reliability-gte:4")
        assert records == [], records

    # reliability-lt
    def test_reliability_lt_yes(self):
        record = self.add_record("spam", "egg", reliability=3)
        records = self.search("reliability-lt:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.reliability == record.reliability, (actual, record)

    def test_reliability_lt_no(self):
        record = self.add_record("spam", "egg", reliability=4)
        records = self.search("reliability-lt:4")
        assert records == [], records

    # reliability-lte
    def test_reliability_lte_yes(self):
        record = self.add_record("spam", "egg", reliability=4)
        records = self.search("reliability-lte:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.reliability == record.reliability, (actual, record)

    def test_reliability_lte_no(self):
        record = self.add_record("spam", "egg", reliability=5)
        records = self.search("reliability-lte:4")
        assert records == [], records

    # validated
    def test_validated_true_yes(self):
        record = self.add_record("spam", "egg", validated=True)
        records = self.search("validated:true")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.validated == record.validated, (actual, record)

    def test_validated_true_no(self):
        record = self.add_record("spam", "egg", validated=False)
        records = self.search("validated:true")
        assert records == [], records

    def test_validated_false_yes(self):
        record = self.add_record("spam", "egg", validated=False)
        records = self.search("validated:false")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.validated == record.validated, (actual, record)

    def test_validated_false_no(self):
        record = self.add_record("spam", "egg", validated=True)
        records = self.search("validated:false")
        assert records == [], records

    # refcount
    def test_refcount_yes(self):
        record = self.add_record("spam", "egg", ref_count=4)
        records = self.search("refcount:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.ref_count == record.ref_count, (actual, record)

    def test_refcount_no(self):
        record = self.add_record("spam", "egg", ref_count=1)
        records = self.search("refcount:4")
        assert records == [], records

    # refcount-gt
    def test_refcount_gt_yes(self):
        record = self.add_record("spam", "egg", ref_count=5)
        records = self.search("refcount-gt:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.ref_count == record.ref_count, (actual, record)

    def test_refcount_gt_no(self):
        record = self.add_record("spam", "egg", ref_count=4)
        records = self.search("refcount-gt:4")
        assert records == [], records

    # refcount-gte
    def test_refcount_gte_yes(self):
        record = self.add_record("spam", "egg", ref_count=5)
        records = self.search("refcount-gte:5")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.ref_count == record.ref_count, (actual, record)

    def test_refcount_gte_no(self):
        record = self.add_record("spam", "egg", ref_count=3)
        records = self.search("refcount-gte:4")
        assert records == [], records

    # refcount-lt
    def test_refcount_lt_yes(self):
        record = self.add_record("spam", "egg", ref_count=3)
        records = self.search("refcount-lt:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.ref_count == record.ref_count, (actual, record)

    def test_refcount_lt_no(self):
        record = self.add_record("spam", "egg", ref_count=4)
        records = self.search("refcount-lt:4")
        assert records == [], records

    # refcount-lte
    def test_refcount_lte_yes(self):
        record = self.add_record("spam", "egg", ref_count=4)
        records = self.search("refcount-lte:4")
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)
        assert actual.ref_count == record.ref_count, (actual, record)

    def test_refcount_lte_no(self):
        record = self.add_record("spam", "egg", ref_count=5)
        records = self.search("refcount-lte:4")
        assert records == [], records

    def test_source_and_trans(self):
        record = self.add_record("spam", "egg")
        fake1 = self.add_record("foo", "egg")
        fake2 = self.add_record("spam", "bar")
        records = self.search("source:spam", queryfilters=["trans:egg"])
        assert len(records) == 1, records
        actual = records[0]

        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_no_matches(self):

        records = self.search("spam", ["egg"])
        assert records == [], records

    def test_1_match_string_qf(self):
        record = self.add_record("spam", "egg")

        records = self.search("spam", ["egg"])
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_one_match_list_queryfilter(self):
        record = self.add_record("spam foo", "egg")

        records = self.search("spam", "foo egg".split())
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_match_both(self):
        record = self.add_record("spam", "egg")

        records = self.search("spam", ["egg"])
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_match_no_queryfilter(self):
        record = self.add_record("spam", "egg")

        records = self.search("spam")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_match_japanese_no_queryfilter(self):
        record = self.add_record("日本語", "英語")

        records = self.search("日本語")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

    def test_match_japanese(self):
        record = self.add_record("日本語", "英語")

        records = self.search("日本語", ["英語"])
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)


class TestGlobalReplace(StoreTester):
    """2.x ``GlobalSearch.replace_find``/``replace_replace``/``replace_all``, data side."""

    def test_replace_find(self):
        found_rec = self.add_record("foo", "bar")
        hit = search.replace_find(self.store, None, "source:*", "XXX", [])

        assert hit.result.source == "XXX", hit.result.source
        assert hit.result.trans == "bar", hit.result.trans
        assert search.store_normalizer(self.store)(hit.result.source) == "xxx", hit.result.source
        assert hit.result.id == found_rec.id, hit.result.id

        assert hit.found == found_rec, hit.found
        assert self.store.get_record(self.mem.id, found_rec.id) == found_rec  # not written yet

    def test_replace_find_with_queryfilters(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("foo", "spam")
        hit = search.replace_find(self.store, None, "source:*", "XXX", ["trans:spam"])

        assert hit.result.source == "XXX", hit.result.source
        assert hit.result.trans == "spam", hit.result.trans
        assert hit.result.id == rec2.id, hit.result.id
        assert hit.found == rec2, hit.found
        assert hit.num_matches == 1

    def test_replace_find_after_id(self):
        rec1 = self.add_record("foo", "bar")
        rec2 = self.add_record("foo", "spam")
        assert search.replace_find(self.store, None, "source:foo", "XXX", [], after_id=rec1.id).found == rec2
        assert search.replace_find(self.store, None, "source:foo", "XXX", [], after_id=rec2.id) is None

    def test_replace_replace(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("spam", "egg")

        stored, duplicate = search.replace_record(self.store, None, rec2.id, "source:*", "XXX")

        assert not duplicate
        assert self.store.memory_size(self.mem.id) == 2
        assert (stored.id, stored.source, stored.trans) == (rec2.id, "XXX", "egg"), stored

    def test_replace_replace_to_dup(self):
        self.add_record("XXX", "bar")
        rec2 = self.add_record("spam", "bar")

        stored, duplicate = search.replace_record(self.store, None, rec2.id, "source:spam", "XXX")

        # 2.x: "There was another record with the same information. Replaced with your changes."
        assert duplicate
        assert self.store.memory_size(self.mem.id) == 1
        assert (stored.id, stored.source, stored.trans) == (rec2.id, "XXX", "bar"), stored

    def test_replace_replace_not_found(self):
        self.add_record("foo", "bar")
        rec2 = self.add_record("spam", "egg")

        assert search.replace_record(self.store, None, rec2.id + 1, "source:does_not_exist", "XXX") is None

    def test_replace_replace_touches_last_modified(self):
        rec = self.add_record("foo", "bar", last_modified=datetime.datetime(2000, 1, 1))
        stored, _ = search.replace_record(self.store, None, rec.id, "source:*", "XXX")
        assert stored.last_modified > rec.last_modified

    def test_replace_all(self):
        self.add_record("foo", "bar")
        self.add_record("spam", "egg")

        assert search.replace_all(self.store, None, "source:*", "XXX", []) == 2

        records = self.store.list_records(self.mem.id, 0, 10)
        assert [(r.source, r.trans) for r in records] == [("XXX", "bar"), ("XXX", "egg")], records

    def test_replace_all_with_queryfilters(self):
        self.add_record("foo", "bar")
        self.add_record("foo", "spam")

        assert search.replace_all(self.store, None, "source:*", "XXX", ["trans:spam"]) == 1

        records = self.store.list_records(self.mem.id, 0, 10)
        assert [(r.source, r.trans) for r in records] == [("foo", "bar"), ("XXX", "spam")], records

    def test_replace_all_delete(self):
        self.add_record("foo", "bar")
        self.add_record("foo", "spam")

        assert search.replace_all(self.store, None, "source:foo", "action:delete", []) == 2

        assert self.store.memory_size(self.mem.id) == 0

    def test_replace_all_across_memories(self):
        other = self.store.create_memory(dict(name="other", memtype="g"))
        self.add_record("foo", "bar")
        self.store.upsert_record(other.id, dict(source="foo", trans="baz"))

        assert search.replace_all(self.store, None, "source:foo", "XXX", []) == 2
        assert search.replace_all(self.store, other.id, "source:XXX", "YYY", []) == 1
        assert self.store.list_records(self.mem.id, 0, 10)[0].source == "XXX"
        assert self.store.list_records(other.id, 0, 10)[0].source == "YYY"
