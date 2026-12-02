#coding: UTF8

import unittest
from memoryserves_2x import model
import edist
import pytest

pytestmark = pytest.mark.legacy_port

class TestGloss100(unittest.TestCase):
    def setUp(self):
        self.records = [model.MemoryRecord(source="foo",
                             trans="bar"),
                        model.MemoryRecord(source="cmyk分解",
                             trans="CMYK separation"),]

    def test_simple(self):
        hits = [r for r in self.records if r.source_cmp in "I luv foo!"]
        assert len(hits) == 1, hits
        assert hits[0].source_cmp == "foo", hits

    def test_mixed(self):
        hits = [r for r in self.records if r.source_cmp in "this has cmyk分解 inside"]
        assert len(hits) == 1, hits
        assert hits[0].source_cmp == "cmyk分解", hits

    def test_mixed_70(self):
        hits = [r for r in self.records if edist.get_subscore(r.source_cmp, "this has cmyk分解 inside") >= .7]
        assert len(hits) == 1, hits
        assert hits[0].source_cmp == "cmyk分解", hits
