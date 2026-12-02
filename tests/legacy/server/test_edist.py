#coding: UTF8

import unittest

from memoryserves import matching

# Ported in step 02: 2.x's edist.get_subscore is memoryserves.matching.subscore. The 2.x
# model is ported in step 03, so a MemoryRecord here is only what these tests use: source_cmp,
# the source normalized with 2.x's default preferences (all three on).
DEFAULT_NORMALIZATION = dict(case=True, width=True, hira=True)


class MemoryRecord:
    def __init__(self, source, trans):
        self.source = source
        self.trans = trans
        self.source_cmp = matching.normalize(source, **DEFAULT_NORMALIZATION)


class TestGloss100(unittest.TestCase):
    def setUp(self):
        self.records = [MemoryRecord(source="foo",
                             trans="bar"),
                        MemoryRecord(source="cmyk分解",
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
        hits = [r for r in self.records if matching.subscore(r.source_cmp, "this has cmyk分解 inside", .7) >= .7]
        assert len(hits) == 1, hits
        assert hits[0].source_cmp == "cmyk分解", hits
