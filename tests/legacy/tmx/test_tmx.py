#coding: UTF8
from memoryserves_2x.TMX import tmx
import pytest

pytestmark = pytest.mark.legacy_port

class TestTmxRecord:
    def test_source(self):
        segs = dict(EN="English", JP="日本語")
        record = tmx.TmxRecord(segs, srclang="EN")
        assert record.Source == "English", (record.Source, record.segs)
    def test_get_segment_jp(self):
        segs = dict(EN="English", JP="日本語")
        record = tmx.TmxRecord(segs, srclang="EN")
        assert record.get_segment("JP") == "日本語", (record.get_segment("JP"), record.segs)
