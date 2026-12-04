"""2.x ``TMX.writer`` tests, ported to ``memoryserves.tmx.writer`` (step 08).

Records are ``Record`` objects now, not dicts; the languages are keyword arguments."""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime

from memoryserves.model import Record
from memoryserves.tmx import XML_LANG, writer


def record(id, source, trans, **fields):
    values = dict(id=id, memory_id=1, source=source, trans=trans, context="", created_by="Ryan", modified_by="",
                  date_created=None, last_modified=None, reliability=0, validated=False, ref_count=0)
    values.update(fields)
    return Record(**values)


class TestCreateTmx:
    def setup_method(self):
        now = datetime(2009, 12, 26, 17, 34, 30, tzinfo=UTC)
        records = [
            record(1, "aa<>aa", "<b>bbb</b>", ref_count=5, modified_by="鈴木", last_modified=now),
            record(2, "ccc\t\n", "ddd", date_created=now),
            record(3, "日本語", "英語", last_modified=now, modified_by="George"),
        ]
        self.doc = writer.create_tmx(records, source_language="JP", target_language="EN-US").decode("utf-8")
        self.mem = ET.fromstring(self.doc.encode("utf-8"))

    def test_xml_declaration(self):
        assert "<?xml version='1.0' encoding='utf-8'?>" in self.doc, self.doc

    def test_nihongo_doc(self):
        assert "<seg>日本語</seg>" in self.doc, self.doc

    def test_eigo_doc(self):
        assert "<seg>英語</seg>" in self.doc, self.doc

    def test_tu_doc(self):
        assert '<tu tuid="1" creationid="Ryan" srclang="JP" usagecount="5" ' in self.doc, self.doc

    def test_entities_doc(self):
        assert "&amp;#10;</seg>" in self.doc, self.doc  # newline becomes &#10; text (escaped once more by XML); tab stays

    def test_num_tus(self):
        assert len(self.mem.find("body").findall("tu")) == 3

    def test_tu_0_creationid(self):
        assert self.mem.find("body/tu").attrib["creationid"] == "Ryan"

    def test_tu_0_changeid(self):
        assert self.mem.find("body/tu").attrib["changeid"] == "鈴木"

    def test_tu_0_tuvs(self):
        assert [tuv.get(XML_LANG) for tuv in self.mem.find("body/tu").findall("tuv")] == ["JP", "EN-US"]

    def test_tu_0_tuv_source_and_escaping(self):
        assert self.mem.find("body/tu/tuv/seg").text == "aa<>aa"
        assert "aa&lt;&gt;aa" in self.doc

    def test_tu_0_tuv_trans_has_no_tags(self):
        assert self.mem.findall("body/tu/tuv/seg")[1].text == "bbb"
