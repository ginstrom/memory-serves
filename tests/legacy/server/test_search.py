#encoding: UTF8
"""
2.x search tests, ported to memoryserves.search and memoryserves.store (step 03).

Records no longer carry ``source_cmp``/``trans_cmp``; where a 2.x test checked them, the port
checks ``norm(...)`` of the text, which is what 2.x stored there. The 2.x search page tests now
call ``search.search_records`` on a store; the page rendering itself (template, ``dirname``,
query-filter links) is step 05's, and those tests stay marked ``legacy_port``. Deleted tests are
listed in the step 03 execution record.
"""

import datetime
import unittest

import pytest

from ..compat import raises

from memoryserves import model
from memoryserves import search
from memoryserves import settings
from memoryserves_2x import model as model_2x
from memoryserves_2x import repository
from .. import fake_cherrypy

UTC = datetime.timezone.utc
norm = settings.DEFAULT_NORMALIZER


def _utc(value):
    if isinstance(value, datetime.datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def make_record(source, trans, **fields):
    fields = {k: _utc(v) for k, v in fields.items()}
    return model.Record(id=0, memory_id=0, source=source, trans=trans, **fields)


class TestMakeXmlFilename(unittest.TestCase):
    def test_bare(self):
        name = "spam"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "spam.ftm", asxml
    def test_text(self):
        name = "spam.txt"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "spam.ftm", asxml
    def test_ftm(self):
        name = "spam.xml"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "spam.ftm", asxml
    def test_fgloss(self):
        name = "spam.xml"
        asxml = search.make_xml_filename(name, False)
        assert asxml == "spam.fgloss", asxml
    def test_period(self):
        name = "spam."
        asxml = search.make_xml_filename(name, True)
        assert asxml == "spam.ftm", asxml
    def test_fullpath_xml(self):
        name = "c:\\path\\spam.ftm"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "c:\\path\\spam.ftm", asxml
    def test_fullpath_bare(self):
        name = "c:\\path\\spam"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "c:\\path\\spam.ftm", asxml
    def test_ftm(self):
        name = "c:\\path\\spam.ftm"
        asxml = search.make_xml_filename(name, True)
        assert asxml == "c:\\path\\spam.ftm", asxml

    def test_spaces(self):
        name = "spam gloss.txt"
        astmx = search.make_xml_filename(name, True)
        assert astmx == "spam_gloss.ftm", astmx

    def test_spaces_fgloss(self):
        name = "spam gloss.txt"
        astmx = search.make_xml_filename(name, False)
        assert astmx == "spam_gloss.fgloss", astmx

    def test_spaces_xml(self):
        name = "spam gloss.xml"
        astmx = search.make_xml_filename(name, True)
        assert astmx == "spam_gloss.ftm", astmx


class TestMakeTmxFilename(unittest.TestCase):
    def test_bare(self):
        name = "spam"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam.tmx", astmx
    def test_text(self):
        name = "spam.txt"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam.tmx", astmx
    def test_xml(self):
        name = "spam.xml"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam.tmx", astmx
    def test_tmx(self):
        name = "spam.tmx"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam.tmx", astmx
    def test_period(self):
        name = "spam."
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam.tmx", astmx
    def test_fullpath_tmx(self):
        name = "c:\\path\\spam.tmx"
        astmx = search.make_tmx_filename(name)
        assert astmx == "c:\\path\\spam.tmx", astmx
    def test_fullpath_bare(self):
        name = "c:\\path\\spam"
        astmx = search.make_tmx_filename(name)
        assert astmx == "c:\\path\\spam.tmx", astmx
    def test_ftm(self):
        name = "c:\\path\\spam.ftm"
        astmx = search.make_tmx_filename(name)
        assert astmx == "c:\\path\\spam.tmx", astmx
    def test_xml(self):
        name = "c:\\path\\spam.xml"
        astmx = search.make_tmx_filename(name)
        assert astmx == "c:\\path\\spam.tmx", astmx

    def test_spaces(self):
        name = "spam gloss.xml"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam_gloss.tmx", astmx

    def test_spaces_xml(self):
        name = "spam gloss.xml"
        astmx = search.make_tmx_filename(name)
        assert astmx == "spam_gloss.tmx", astmx


class TestSetPagination(unittest.TestCase):
    def test_set_pagination(self):
        """
        def set_pagination(context, page, count, start):
        Set the pagination information for search and browse pages

        page = int(page)
        context["num"] = format_num(count)
        context["page"] = page
        end = start + PAGE_SIZE

        context["has_next"] = count > end
        context["next_page"] = page+1
        context["has_prev"] = page > 1
        context["prev_page"] = page-1
        context["page_size"] = PAGE_SIZE

        extra = min(1, count % PAGE_SIZE)
        context["num_pages"] = format_num((count / PAGE_SIZE) + extra)
        return context
        """

        page = "1"
        count = 1001
        old_page_size = search.PAGE_SIZE
        try:
            search.PAGE_SIZE = 10
            context = search.set_pagination({}, page, count)

            assert context["num"] == "1,001", context
            assert context["has_next"] == True, context
            assert context["has_prev"] == False, context
            assert context["page_size"] == 10, context
            assert context["prev_page"] == 0, context
            assert context["next_page"] == 2, context
            assert context["num_pages"] == "101", context

            assert context["page_start"] == 0, context
            assert context["page_end"] == 10, context
            assert context["pages"] == list(range(1,11)), context


        finally:
            search.PAGE_SIZE = old_page_size


class TestMemTruther(object):
    def test_true(self):
        assert search.mem_truther("true") == "true"

    def test_foo(self):
        assert search.mem_truther("foo") == "false"

class TestTermToDate(unittest.TestCase):
    @raises(ValueError)
    def test_empty(self):
        search.term_to_date("")

    def test_hyphens(self):
        when = search.term_to_date("2000-10-1")
        assert when.year == 2000, when
        assert when.month == 10, when
        assert when.day == 1, when

    def test_slashes(self):
        when = search.term_to_date("2000/10/1")
        assert when.year == 2000, when
        assert when.month == 10, when
        assert when.day == 1, when


class TestSearchQuery(unittest.TestCase):
    def test_init(self):
        sq = search.SearchQuery("foo")
        assert sq.querytype == "general", sq
        assert sq.isregex == False, sq
        assert sq.query == "foo", sq

    def test_source(self):
        sq = search.SearchQuery("source:test_term")
        assert sq.querytype == "source", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_trans(self):
        sq = search.SearchQuery("trans:test_term")
        assert sq.querytype == "trans", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_context(self):
        sq = search.SearchQuery("context:test_term")
        assert sq.querytype == "context", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

        # created
    def test_created_by(self):
        sq = search.SearchQuery("created-by:test_term")
        assert sq.querytype == "created-by", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_created_before(self):
        sq = search.SearchQuery("created-before:test_term")
        assert sq.querytype == "created-before", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_created_after(self):
        sq = search.SearchQuery("created-after:test_term")
        assert sq.querytype == "created-after", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

        # modified
    def test_modified_by(self):
        sq = search.SearchQuery("modified-by:test_term")
        assert sq.querytype == "modified-by", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_modified_before(self):
        sq = search.SearchQuery("modified-before:test_term")
        assert sq.querytype == "modified-before", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_modified_after(self):
        sq = search.SearchQuery("modified-after:test_term")
        assert sq.querytype == "modified-after", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

        # reliability
    def test_reliability_gt(self):
        sq = search.SearchQuery("reliability-gt:test_term")
        assert sq.querytype == "reliability-gt", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_reliability_gte(self):
        sq = search.SearchQuery("reliability-gte:test_term")
        assert sq.querytype == "reliability-gte", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_reliability_lt(self):
        sq = search.SearchQuery("reliability-lt:test_term")
        assert sq.querytype == "reliability-lt", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_reliability_lte(self):
        sq = search.SearchQuery("reliability-lte:test_term")
        assert sq.querytype == "reliability-lte", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_reliability(self):
        sq = search.SearchQuery("reliability:test_term")
        assert sq.querytype == "reliability", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

        # validated
    def test_validated(self):
        sq = search.SearchQuery("validated:test_term")
        assert sq.querytype == "validated", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

        # ref_count
    def test_refcount(self):
        sq = search.SearchQuery("refcount:test_term")
        assert sq.querytype == "refcount", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_refcount_gt(self):
        sq = search.SearchQuery("refcount-gt:test_term")
        assert sq.querytype == "refcount-gt", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_refcount_gte(self):
        sq = search.SearchQuery("refcount-gte:test_term")
        assert sq.querytype == "refcount-gte", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_refcount_lt(self):
        sq = search.SearchQuery("refcount-lt:test_term")
        assert sq.querytype == "refcount-lt", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

    def test_refcount_lte(self):
        sq = search.SearchQuery("refcount-lte:test_term")
        assert sq.querytype == "refcount-lte", sq
        assert sq.isregex == False, sq
        assert sq.query == "test_term", sq

class TestSearchQueryRegex(unittest.TestCase):
    def test_init(self):
        sq = search.SearchQuery("regex:foo")
        assert sq.querytype == "general", sq
        assert sq.isregex == True, sq
        assert sq.query == "foo", sq

    def test_source(self):
        sq = search.SearchQuery("source:regex:test_term")
        assert sq.querytype == "source", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_trans(self):
        sq = search.SearchQuery("trans:regex:test_term")
        assert sq.querytype == "trans", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_context(self):
        sq = search.SearchQuery("context:regex:test_term")
        assert sq.querytype == "context", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

        # created
    def test_created_by(self):
        sq = search.SearchQuery("created-by:regex:test_term")
        assert sq.querytype == "created-by", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_created_before(self):
        sq = search.SearchQuery("created-before:regex:test_term")
        assert sq.querytype == "created-before", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_created_after(self):
        sq = search.SearchQuery("created-after:regex:test_term")
        assert sq.querytype == "created-after", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

        # modified
    def test_modified_by(self):
        sq = search.SearchQuery("modified-by:regex:test_term")
        assert sq.querytype == "modified-by", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_modified_before(self):
        sq = search.SearchQuery("modified-before:regex:test_term")
        assert sq.querytype == "modified-before", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_modified_after(self):
        sq = search.SearchQuery("modified-after:regex:test_term")
        assert sq.querytype == "modified-after", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

        # reliability
    def test_reliability_gt(self):
        sq = search.SearchQuery("reliability-gt:regex:test_term")
        assert sq.querytype == "reliability-gt", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_reliability_gte(self):
        sq = search.SearchQuery("reliability-gte:regex:test_term")
        assert sq.querytype == "reliability-gte", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_reliability_lt(self):
        sq = search.SearchQuery("reliability-lt:regex:test_term")
        assert sq.querytype == "reliability-lt", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_reliability_lte(self):
        sq = search.SearchQuery("reliability-lte:regex:test_term")
        assert sq.querytype == "reliability-lte", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_reliability(self):
        sq = search.SearchQuery("reliability:regex:test_term")
        assert sq.querytype == "reliability", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

        # validated
    def test_validated(self):
        sq = search.SearchQuery("validated:regex:test_term")
        assert sq.querytype == "validated", sq
        assert sq.isregex is True, sq
        assert sq.query == "test_term", sq

    def test_validated_regex_order_reversed(self):
        sq = search.SearchQuery("regex:validated:test_term")
        assert sq.querytype == "validated", sq
        assert sq.isregex is True, sq
        assert sq.query == "test_term", sq

        # ref_count
    def test_refcount(self):
        sq = search.SearchQuery("refcount:regex:test_term")
        assert sq.querytype == "refcount", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_refcount_gt(self):
        sq = search.SearchQuery("refcount-gt:regex:test_term")
        assert sq.querytype == "refcount-gt", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_refcount_gte(self):
        sq = search.SearchQuery("refcount-gte:regex:test_term")
        assert sq.querytype == "refcount-gte", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_refcount_lt(self):
        sq = search.SearchQuery("refcount-lt:regex:test_term")
        assert sq.querytype == "refcount-lt", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

    def test_refcount_lte(self):
        sq = search.SearchQuery("refcount-lte:regex:test_term")
        assert sq.querytype == "refcount-lte", sq
        assert sq.isregex == True, sq
        assert sq.query == "test_term", sq

class TestDoReplacement(unittest.TestCase):
    def setUp(self):

        self.record = make_record("The source string", "The translation string",
                                   context="This is the context",
                                   date_created=datetime.datetime(2009, 1, 1),
                                   created_by="Ryan Ginstrom",
                                   last_modified=datetime.datetime(2009, 2, 1),
                                   modified_by="Ryan Ginstrom",
                                   reliability=5,
                                   validated=True)

    def test_no_tag(self):
        context = dict(found=self.record,
                       replacefrom="The",
                       replaceto="That")
        result = search.do_replacement(context)
        assert result.source == "That source string", result
        assert result.trans == "That translation string", result
        assert norm(result.source) == "that source string", result
        assert norm(result.trans) == "that translation string", norm(result.trans)


    def test_source(self):
        context = dict(found=self.record,
                       replacefrom="source:source",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.source == "The xxx string", result
        assert norm(result.source) == "the xxx string", norm(result.source)

    def test_source_bold(self):
        self.record.source = "<b>I love source</b>"
        context = dict(found=self.record,
                       replacefrom="source:source",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.source == "<b>I love xxx</b>", result
        assert norm(result.source) == "i love xxx", result

    def test_source_not_changed(self):
        context = dict(found=self.record,
                       replacefrom="source:source",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert self.record.source == "The source string", self.record
        assert norm(self.record.source) == "the source string", self.record

    def test_source_japanese(self):
        self.record.source = "本日は晴天なり"
        context = dict(found=self.record,
                       replacefrom="source:本日",
                       replaceto="昨夜")
        result = search.do_replacement(context)
        assert result.source == "昨夜は晴天なり", result
        assert norm(result.source) == "昨夜ハ晴天ナリ", norm(result.source)

    def test_source_asterisk(self):
        context = dict(found=self.record,
                       replacefrom="source:*",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.source == "xxx", result
        assert norm(result.source) == "xxx", result

    def test_trans(self):
        context = dict(found=self.record,
                       replacefrom="trans:translation",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.trans == "The xxx string", result
        assert norm(result.trans) == "the xxx string", result

    def test_trans_asterisk(self):
        context = dict(found=self.record,
                       replacefrom="trans:*",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.trans == "xxx", result
        assert norm(result.trans) == "xxx", result

    def test_context(self):
        context = dict(found=self.record,
                       replacefrom="context:context",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.context == "This is the xxx", result
        assert self.record.context == "This is the context", self.record

    def test_context_asterisk(self):
        context = dict(found=self.record,
                       replacefrom="context:*",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.context == "xxx", result

    def test_created_by(self):
        context = dict(found=self.record,
                       replacefrom="created-by:Ginstrom",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.created_by == "Ryan xxx", result

    def test_created_by_asterisk(self):
        context = dict(found=self.record,
                       replacefrom="created-by:*",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.created_by == "xxx", result

    def test_modified_by(self):
        context = dict(found=self.record,
                       replacefrom="modified-by:Ginstrom",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.modified_by == "Ryan xxx", result

    def test_modified_by_asterisk(self):
        main_key = "modified_by"
        context = dict(found=self.record,
                       replacefrom="modified-by:*",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.modified_by == "xxx", result

    def test_reliability(self):
        context = dict(found=self.record,
                       replacefrom="reliability:",
                       replaceto="8")
        result = search.do_replacement(context)
        assert result.reliability == 8, result

    def test_validated(self):
        context = dict(found=self.record,
                       replacefrom="validated:",
                       replaceto="false")
        result = search.do_replacement(context)
        assert result.validated == False, result

    def test_refcount(self):
        context = dict(found=self.record,
                       replacefrom="refcount:",
                       replaceto="101")
        result = search.do_replacement(context)

        assert result.ref_count == 101, result

    def test_created(self):
        context = dict(found=self.record,
                       replacefrom="created:",
                       replaceto="2000-05-15")
        result = search.do_replacement(context)

        assert result.date_created.year == 2000, result
        assert result.date_created.month == 5, result
        assert result.date_created.day == 15, result

    def test_modified(self):
        context = dict(found=self.record,
                       replacefrom="modified:",
                       replaceto="1999-8-30")
        result = search.do_replacement(context)

        assert result.last_modified.year == 1999, result
        assert result.last_modified.month == 8, result
        assert result.last_modified.day == 30, result



class TestDoReplacementRegex(unittest.TestCase):
    def setUp(self):

        self.record = make_record("The source string", "The translation string",
                                   context="This is the context",
                                   date_created=datetime.datetime(2009, 1, 1),
                                   created_by="Ryan Ginstrom",
                                   last_modified=datetime.datetime(2009, 2, 1),
                                   modified_by="Ryan Ginstrom",
                                   reliability=5,
                                   validated=True)


    def test_no_tag(self):
        context = dict(found=self.record,
                       replacefrom="regex:The\\s",
                       replaceto="That-")
        result = search.do_replacement(context)
        assert result.source == "That-source string", result
        assert result.trans == "That-translation string", result
        assert norm(result.source) == "that-source string", result
        assert norm(result.trans) == "that-translation string", norm(result.trans)

    def test_source(self):
        context = dict(found=self.record,
                       replacefrom="source:regex:s\\wurce",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.source == "The xxx string", result
        assert norm(result.source) == "the xxx string", norm(result.source)

    def test_source_bold(self):
        self.record.source = "<b>I love source</b>"
        context = dict(found=self.record,
                       replacefrom="source:regex:so\\wrce",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.source == "<b>I love xxx</b>", result
        assert norm(result.source) == "i love xxx", result

    def test_source_not_changed(self):
        context = dict(found=self.record,
                       replacefrom="source:regex:source",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert self.record.source == "The source string", self.record
        assert norm(self.record.source) == "the source string", self.record

    def test_source_japanese(self):
        self.record.source = "本日は晴天なり"
        context = dict(found=self.record,
                       replacefrom="source:regex:晴天なり",
                       replaceto="昨夜")
        result = search.do_replacement(context)
        assert result.source == "本日は昨夜", result
        assert norm(result.source).endswith("昨夜"), norm(result.source)

    def test_trans(self):
        context = dict(found=self.record,
                       replacefrom="trans:regex:(translation)\\s(string)",
                       replaceto="\\2 \\1")
        result = search.do_replacement(context)
        assert result.trans == "The string translation", result
        assert norm(result.trans) == "the string translation", result

    def test_context(self):
        context = dict(found=self.record,
                       replacefrom="context:regex:context",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.context == "This is the xxx", result
        assert self.record.context == "This is the context", self.record.context

    def test_created_by(self):
        context = dict(found=self.record,
                       replacefrom="created-by:regex:G[io]nstrom",
                       replaceto="xxx")
        result = search.do_replacement(context)
        assert result.created_by == "Ryan xxx", result.created_by

    def test_modified_by(self):
        context = dict(found=self.record,
                       replacefrom="modified-by:regex:(\\w+)\\s(\\w+)",
                       replaceto="\\2 \\1")
        result = search.do_replacement(context)
        assert result.modified_by == "Ginstrom Ryan", result.modified_by


class SearchTester(unittest.TestCase):
    """2.x search page tests through the 2.x handler, for step 05."""
    def setUp(self):
        model_2x.Data.memories = {}
        model_2x.Data.users = {}
        model_2x.Data.log = []

        self.repo = self.repotype()

        self.renderer = fake_cherrypy.FakeRenderer()
        repository.render = self.renderer.render

        mem = model_2x.Memory("SearchTester", "m")
        mem.id = 1
        model_2x.Data.memories[1] = model_2x.TranslationMemory(model_2x.mem2d(mem))

    def add_record(self, source, trans, **kwds):
        rec = model_2x.MemoryRecord(source, trans)
        records = list(model_2x.Data.memories.values())[0].mem["records"]
        key = (rec.source, rec.trans)
        records[key] = rec
        records[key].update(kwds)
        return records[key]

@pytest.mark.legacy_port  # step 05: the search page (dirname)
class TestSearchGlossaries(SearchTester):
    repotype = repository.Glossaries

    def test_dirname(self):
        self.repo.search("1", "1", "spam", ["egg"])

        dirname = self.renderer.context["dirname"]
        assert dirname == "glossaries", self.renderer.context

@pytest.mark.legacy_port  # step 05: the search page (template, dirname, links, no filter)
class TestSearchMemoriesPage(SearchTester):
    repotype = repository.Memories

    def test_dirname(self):

        self.repo.search("1", "1", "spam", ["egg"])

        dirname = self.renderer.context["dirname"]
        assert dirname == "memories", self.renderer.context

    def test_string_qf_to_list(self):
        self.repo.search("1", "1", "spam", "egg")

        queryfilters = self.renderer.context["queryfilters"]
        expected = [{'removelink': '?queryfilters=spam', 'term': 'egg'}, {'removelink': '?queryfilters=egg', 'term': 'spam'}]
        assert queryfilters == expected, queryfilters
        assert isinstance(queryfilters[0], dict), queryfilters

    def test_empty_string(self):
        self.add_record("spam", "egg")
        self.repo.search("1", "1", "")

        assert self.renderer.page == "search/search.html", self.renderer.page
        assert self.renderer.context["records"] == [], self.renderer.context

class StoreSearchTester:
    """The data side of 2.x ``Repository.search``: ``search.search_records`` on a store."""

    @pytest.fixture(autouse=True)
    def _store(self, store):
        self.store = store
        self.mem = store.create_memory(dict(name="SearchTester", memtype="m"))

    def add_record(self, source, trans, **kwds):
        kwds = {k: _utc(v) for k, v in kwds.items()}
        rec, _ = self.store.upsert_record(self.mem.id, dict(source=source, trans=trans, **kwds))
        return rec

    def search(self, tofind, queryfilters=None):
        queryfilters = search.get_queryfilters(tofind, queryfilters)
        return search.search_records(self.store, self.mem.id, queryfilters)

class TestSearchTags(StoreSearchTester):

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

    def test_source_japanese(self):
        record = self.add_record("日本語はよし", "英語")
        records = self.search("source:日本語はよし")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)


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

    def test_trans_japanese(self):
        record = self.add_record("日本語はよし", "はよし")
        records = self.search("trans:はよし")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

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

    def test_context_japanese(self):
        record = self.add_record("日本語はよし", "foo", context="はよし")
        records = self.search("context:はよし")
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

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
        self.add_record("foo", "bar", last_modified=datetime.datetime(2007, 1, 1))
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
        self.add_record("spam", "egg", validated=False)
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



class TestSearchMemories(StoreSearchTester):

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

    def test_match_japanese_with_hiragana(self):
        record = self.add_record("日本語はよし", "英語")

        records = self.search("日本語はよし", ["英語"])
        assert len(records) == 1, records
        actual = records[0]
        assert actual.source == record.source, (actual, record)
        assert actual.trans == record.trans, (actual, record)

class TestSmoothQueryfilters(unittest.TestCase):
    def test_string(self):
        queryfilters = "English"
        qf = search.smooth_queryfilters(queryfilters)
        assert qf == ["English"], qf

    def test_list(self):
        queryfilters = "English 日本語".split()
        qf = search.smooth_queryfilters(queryfilters)
        assert qf == ["English", "日本語"], qf

class TestRefineQuery(unittest.TestCase):
    def setUp(self):
        self.records = [make_record("spam", "foo",
                        context="xxx",
                        reliability=0,
                        validated=True,
                        created_by="Ryan Ginstrom",
                        modified_by="Santa Klaus",
                        ref_count=0),

                        make_record("egg", "bar",
                        context="yyy",
                        reliability=5,
                        validated=False,
                        created_by="Ted Bundy",
                        modified_by="Easter Bunny",
                        ref_count=5)]

    def test_source_spam(self):
        records = list(search.refine_query(self.records, "source:spam"))
        assert len(records) == 1, records
        assert records[0].source == "spam", records

    def test_source_asterisk(self):
        records = list(search.refine_query(self.records, "source:*"))
        assert len(records) == 2, records
        assert records[0].source == "spam", records
        assert records[1].source == "egg", records

    def test_reliability_5(self):
        records = list(search.refine_query(self.records, "reliability:5"))
        assert len(records) == 1, records
        assert records[0].source == "egg", records

    def test_trans_spam(self):
        records = list(search.refine_query(self.records, "trans:foo"))
        assert len(records) == 1, records
        assert records[0].trans == "foo", records

    def test_trans_asterisk(self):
        records = list(search.refine_query(self.records, "trans:*"))
        assert len(records) == 2, records
        assert records[0].trans == "foo", records
        assert records[1].trans == "bar", records

    def test_context_spam(self):
        records = list(search.refine_query(self.records, "context:xxx"))
        assert len(records) == 1, records
        assert records[0].context == "xxx", records

    def test_context_asterisk(self):
        records = list(search.refine_query(self.records, "context:*"))
        assert len(records) == 2, records
        assert records[0].context == "xxx", records
        assert records[1].context == "yyy", records

    def test_created_by_spam(self):
        records = list(search.refine_query(self.records, "created-by:Ryan"))
        assert len(records) == 1, records
        assert records[0].created_by == "Ryan Ginstrom", records

    def test_created_by_asterisk(self):
        records = list(search.refine_query(self.records, "created-by:*"))
        assert len(records) == 2, records
        assert records[0].created_by == "Ryan Ginstrom", records
        assert records[1].created_by == "Ted Bundy", records

    def test_modified_by_spam(self):
        records = list(search.refine_query(self.records, "modified-by:Santa"))
        assert len(records) == 1, records
        assert records[0].modified_by == "Santa Klaus", records

    def test_modified_by_asterisk(self):
        records = list(search.refine_query(self.records, "modified-by:*"))
        assert len(records) == 2, records
        assert records[0].modified_by == "Santa Klaus", records
        assert records[1].modified_by == "Easter Bunny", records


class TestRefineQueryRegex(unittest.TestCase):
    def setUp(self):
        self.records = [make_record("spam is cool", "<b>Food <i>gets</i> eaten</b>",
                        context="xxx",
                        reliability=0,
                        validated=True,
                        created_by="Ryan Ginstrom",
                        modified_by="Santa Klaus",
                        ref_count=0),

                        make_record("egg follows bacon", "bars precede spam",
                        context="yyy",
                        reliability=5,
                        validated=False,
                        created_by="Ted Bundy",
                        modified_by="Easter Bunny",
                        ref_count=5)]

    def test_general_spam(self):
        records = list(search.refine_query(self.records, "regex:sp\\wm"))
        assert records == self.records, (records, self.records)

    def test_source_spam(self):
        records = list(search.refine_query(self.records, "source:regex:sp\\wm"))
        assert len(records) == 1, records
        assert records[0].source == "spam is cool", records

    def test_trans_food(self):
        records = list(search.refine_query(self.records, "trans:regex:Foo\\w gets"))
        assert len(records) == 1, records
        assert records[0].trans == "<b>Food <i>gets</i> eaten</b>", records

    def test_context_spam(self):
        records = list(search.refine_query(self.records, "context:regex:xxx"))
        assert len(records) == 1, records
        assert records[0].context == "xxx", records


    def test_created_by_spam(self):
        records = list(search.refine_query(self.records, "created-by:regex:Ryan"))
        assert len(records) == 1, records
        assert records[0].created_by == "Ryan Ginstrom", records


    def test_modified_by_spam(self):
        records = list(search.refine_query(self.records, "modified-by:regex:Santa"))
        assert len(records) == 1, records
        assert records[0].modified_by == "Santa Klaus", records



class TestRefineReplaceFrom(unittest.TestCase):
    def setUp(self):
        self.records = [make_record(source, trans)
                   for source, trans in zip("spam egg".split(), "foo bar".split())]

    def test_xxx(self):
        self.records = [make_record(source, trans)
                   for source, trans in zip("xxx xxx".split(), "yyy zzz".split())]

        records = list(search.refine_replacefrom(self.records, "xxx"))
        assert len(records) == 2, records

    def test_created(self):
        records = list(search.refine_replacefrom(self.records, "created:foo"))
        assert records == self.records, (records, self.records)

    def test_reliability(self):
        records = list(search.refine_replacefrom(self.records, "reliability:foo"))
        assert records == self.records, (records, self.records)

    def test_validated(self):
        records = list(search.refine_replacefrom(self.records, "validated:foo"))
        assert records == self.records, (records, self.records)

    def test_refcount(self):
        records = list(search.refine_replacefrom(self.records, "refcount:foo"))
        assert records == self.records, (records, self.records)

    def test_modified(self):
        records = list(search.refine_replacefrom(self.records, "modified:foo"))
        assert records == self.records, (records, self.records)

    def test_source(self):
        records = list(search.refine_replacefrom(self.records, "source:spam"))
        len(records) == 1, records
        record = records[0]
        assert record.source == "spam", record

    def test_source_asterisk(self):
        records = list(search.refine_replacefrom(self.records, "source:*"))
        assert len(records) == 2, records
        rec1, rec2 = records
        assert rec1.source == "spam", rec1
        assert rec2.source == "egg", rec2

    def test_trans(self):
        records = list(search.refine_replacefrom(self.records, "trans:bar"))
        len(records) == 1, records
        record = records[0]
        assert record.trans == "bar", record

    def test_trans(self):
        records = list(search.refine_replacefrom(self.records, "trans:*"))
        assert len(records) == 2, records
        rec1, rec2 = records
        assert rec1.source == "spam", rec1
        assert rec2.source == "egg", rec2


class TestMakeQueryLink(unittest.TestCase):

    def test_empty(self):
        link = search.make_querylink([])
        assert link == "", link

    def test_one(self):
        link = search.make_querylink(["foo"])
        assert link == "?queryfilters=foo", link

    def test_two(self):
        link = search.make_querylink("foo bar".split())
        assert link == "?queryfilters=foo&amp;queryfilters=bar", link

    def test_one_amp(self):
        link = search.make_querylink("&".split())
        assert link == "?queryfilters=%26", link

    def test_two_amp(self):
        link = search.make_querylink("& foo".split())
        assert link == "?queryfilters=%26&amp;queryfilters=foo", link

    def test_Japaenese(self):
        link = search.make_querylink(["日本語"])
        assert link == "?queryfilters=%E6%97%A5%E6%9C%AC%E8%AA%9E", link
