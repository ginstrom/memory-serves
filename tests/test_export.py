"""Export to Felix XML, TMX and ZIP (step 08, R10), through ``memoryserves.export``."""

import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from memoryserves import __version__, export
from memoryserves.store import NotFound
from memoryserves.tmx import validator
from memoryserves.web import mem_parser

EXPECTED = Path(__file__).resolve().parents[1] / "fixtures" / "export" / "expected-memory.xml"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def utc(*args):
    return datetime(*args, tzinfo=UTC)


@pytest.fixture(autouse=True)
def utc_file_times(monkeypatch):
    """Felix file times are local time; the tests pin them to UTC so they don't depend on the zone."""
    monkeypatch.setattr(export, "_to_local", lambda when: when)


def seed_memory(store, **overrides):
    """The data of ``fixtures/export/expected-memory.xml`` (rendered from 2.x's ``memory.xml`` template)."""
    fields = {"name": "日本語 Mem", "memtype": "m", "creator": 'Ryan & "Co" <x>', "created_on": utc(2009, 1, 2, 3, 4, 5),
              "source_language": "Japanese", "target_language": "English"}  # fmt: skip
    memory = store.create_memory({**fields, **overrides})
    store.upsert_record(memory.id, {
        "source": "<b>東京</b>に行く", "trans": "Go to <b>Tokyo</b>", "context": "ctx & <more>",
        "created_by": "ann", "modified_by": "bob", "date_created": utc(2010, 5, 6, 7, 8, 9),
        "last_modified": utc(2011, 12, 13, 14, 15, 16), "reliability": 7, "validated": True, "ref_count": 3,
    })  # fmt: skip
    store.upsert_record(memory.id, {
        "source": 'a & b < c "q" d', "trans": "tab\x01ctl", "context": "",
        "created_by": "ann", "modified_by": "ann", "date_created": utc(2012, 1, 2, 3, 4, 5),
        "last_modified": utc(2012, 1, 2, 3, 4, 5), "reliability": 0, "validated": False, "ref_count": 0,
    })  # fmt: skip
    return store.get_memory(memory.id)


def add(store, memory, source, trans, **fields):
    return store.upsert_record(memory.id, {"source": source, "trans": trans, **fields})[0]


# ---------------------------------------------------------------------------- Felix XML


def test_felix_xml_round_trips_through_the_felix_reader(store):
    memory = seed_memory(store)
    add(store, memory, "x ]]> y", "z")
    data, name = export.felix_xml(store, memory.id)
    assert name == "日本語_Mem.ftm"
    root = ET.fromstring(data)  # well-formed, UTF-8
    records = list(mem_parser.get_records(root))
    assert len(records) == 3 == store.memory_size(memory.id)
    got = [mem_parser.record_fields(r) for r in records]
    first, second, third = got
    assert (first["source"], first["trans"], first["context"]) == ("<b>東京</b>に行く", "Go to <b>Tokyo</b>", "ctx & <more>")
    assert (first["reliability"], first["validated"], first["ref_count"]) == (7, True, 3)
    assert second["source"] == 'a & b < c "q" d'
    assert second["trans"] == "tab&#1;ctl"  # 2.x writes control characters 1-9 as &#N; text
    assert (third["source"], third["trans"]) == ("x ]]> y", "z")
    assert root.findtext("head/num_records") == "3"
    assert root.findtext("head/creator") == 'Ryan & "Co" <x>'
    assert root.findtext("head/is_memory") == "true"


def test_felix_xml_equals_what_2x_rendered_for_the_same_data(store):
    """``fixtures/export/expected-memory.xml`` is 2.1.3's ``memory.xml`` template (Mako) rendered on
    this data. The one deliberate difference is the escaped creator (2.x wrote it raw)."""
    data, _ = export.felix_xml(store, seed_memory(store).id)
    expected = EXPECTED.read_bytes().replace(b"{version}", __version__.encode())
    assert data == expected


def test_felix_xml_has_2x_names_and_attributes(store):
    root = ET.fromstring(export.felix_xml(store, seed_memory(store).id)[0])
    expected = ET.fromstring(EXPECTED.read_bytes().replace(b"{version}", b"x"))
    assert root.tag == expected.tag == "memory"
    assert [e.tag for e in root.find("head")] == [e.tag for e in expected.find("head")]
    for ours, theirs in zip(root.iter("record"), expected.iter("record"), strict=True):
        assert [e.tag for e in ours] == [e.tag for e in theirs]
        assert ours.attrib == theirs.attrib == {}


def test_glossary_is_a_memory_root_with_is_memory_false_and_fgloss_name(store):
    glossary = seed_memory(store, name="My terms", memtype="g")
    data, name = export.felix_xml(store, glossary.id)
    root = ET.fromstring(data)
    assert name == "My_terms.fgloss"
    assert root.tag == "memory"  # 2.x's glossary files also have a <memory> root
    assert root.findtext("head/is_memory") == "false"


def test_felix_xml_of_a_missing_memory_raises_not_found(store):
    with pytest.raises(NotFound):
        export.felix_xml(store, 99)


def test_felix_xml_pages_through_the_records_in_id_order(store, monkeypatch):
    memory = seed_memory(store)
    for i in range(7):
        add(store, memory, f"s{i}", f"t{i}")
    monkeypatch.setattr(export, "PAGE_SIZE", 3)
    seen = []
    real = store.list_records
    monkeypatch.setattr(store, "list_records", lambda mid, off, lim: seen.append((off, lim)) or real(mid, off, lim))
    root = ET.fromstring(export.felix_xml(store, memory.id)[0])
    assert [int(e.text) for e in root.iter("id")] == list(range(1, 10))
    assert seen == [(0, 3), (3, 3), (6, 3), (9, 3)]
    assert root.findtext("head/num_records") == "9"


def test_an_empty_memory_exports(store):
    memory = store.create_memory({"name": "Empty", "memtype": "m"})
    root = ET.fromstring(export.felix_xml(store, memory.id)[0])
    assert root.findtext("head/num_records") == "0"
    assert list(root.iter("record")) == []


# ---------------------------------------------------------------------------- lone surrogates (policy)


def test_clean_joins_surrogate_pairs_and_replaces_lone_surrogates_with_fffd():
    assert export.clean("plain 日本") == "plain 日本"
    assert export.clean("a😀b") == "a\U0001f600b"  # a pair stored as two code points (2.x narrow builds)
    assert export.clean("a\ud83db") == "a�b"  # lone high
    assert export.clean("a\ude00b") == "a�b"  # lone low
    assert export.clean("\ude00\ud83d") == "��"  # wrong order is not a pair
    assert export.clean("\U0001f600") == "\U0001f600"


def test_exports_hold_no_lone_surrogates_and_still_parse(store):
    memory = seed_memory(store, name="n\ud800ame", creator="c\udc00")
    add(store, memory, "lone\ud800 high", "tr\udfffans", context="pair😀")
    felix = export.felix_xml(store, memory.id)
    root = ET.fromstring(felix[0])
    assert "\ud800" not in felix[1] and felix[1].startswith("n�ame")
    assert root.findtext("head/creator") == "c�"
    fields = [mem_parser.record_fields(r) for r in mem_parser.get_records(root)][-1]
    assert (fields["source"], fields["trans"], fields["context"]) == ("lone� high", "tr�ans", "pair\U0001f600")
    tmx_data, tmx_name = export.tmx(store, memory.id)
    assert validator.validate_data(tmx_data)
    assert "lone� high" in tmx_data.decode("utf-8")
    assert "\ud800" not in tmx_name
    entry = zipfile.ZipFile(io.BytesIO(export.all_zip(store))).namelist()[0]
    assert "\ud800" not in entry


# ---------------------------------------------------------------------------- TMX


def test_tmx_validates_and_has_one_tu_per_record(store):
    memory = seed_memory(store)
    data, name = export.tmx(store, memory.id)
    assert name == "日本語_Mem.tmx"
    assert validator.validate_data(data)
    root = ET.fromstring(data)
    tus = list(root.iter("tu"))
    assert len(tus) == store.memory_size(memory.id) == 2
    assert root.find("header").get("srclang") == "JA"
    assert [[tuv.get(XML_LANG) for tuv in tu.iter("tuv")] for tu in tus] == [["JA", "EN"], ["JA", "EN"]]
    first = tus[0]
    assert first.get("tuid") == "1" and first.get("usagecount") == "3" and first.get("creationid") == "ann"
    assert first.get("creationdate") == "20100506T070809Z" and first.get("changeid") == "bob"
    assert [seg.text for seg in first.iter("seg")] == ["東京に行く", "Go to Tokyo"]  # 2.x strips tags
    assert [seg.text for seg in tus[1].iter("seg")][1] == "tab&#1;ctl"


def test_tmx_without_languages_raises_and_with_codes_succeeds(store):
    memory = seed_memory(store, source_language="", target_language="Klingon")
    with pytest.raises(export.LanguagesRequired):
        export.tmx(store, memory.id)
    with pytest.raises(export.LanguagesRequired):
        export.tmx(store, memory.id, src_code="EN")  # the other language is still unknown
    data, _ = export.tmx(store, memory.id, src_code="EN-US", trans_code="FR")
    root = ET.fromstring(data)
    assert root.find("header").get("srclang") == "EN-US"
    assert [tuv.get(XML_LANG) for tuv in root.iter("tuv")][:2] == ["EN-US", "FR"]


def test_tmx_codes_may_be_given_as_names_but_unknown_ones_are_refused(store):
    memory = seed_memory(store, source_language="", target_language="")
    data, _ = export.tmx(store, memory.id, src_code="Japanese", trans_code="EN")  # a name, and a code
    assert ET.fromstring(data).find("header").get("srclang") == "JA"
    with pytest.raises(export.LanguagesRequired):
        export.tmx(store, memory.id, src_code="Japanese", trans_code="zz")


def test_tmx_of_a_missing_memory_raises_not_found(store):
    with pytest.raises(NotFound):
        export.tmx(store, 99)


def test_the_validator_rejects_bad_tmx():
    with pytest.raises(validator.TmxValidationError, match="XML Compliance"):
        validator.validate_data(b"<tmx")
    with pytest.raises(validator.TmxValidationError, match="General Structure"):
        validator.validate_data(b'<tmx version="1.4"><header/></tmx>')
    with pytest.raises(validator.TmxValidationError, match="General Structure"):
        validator.validate_data(b"<other><header/><body/></other>")
    assert validator.validate_data(b'<?xml version="1.0"?><tmx version="1.4"><header/><body/></tmx>')


# ---------------------------------------------------------------------------- ZIP


def test_all_zip_has_one_parsable_entry_per_memory_and_glossary(store):
    memory = seed_memory(store)
    glossary = seed_memory(store, name="Terms", memtype="g")
    other = store.create_memory({"name": "Other", "memtype": "m"})
    archive = zipfile.ZipFile(io.BytesIO(export.all_zip(store)))
    assert archive.namelist() == ["日本語_Mem.ftm", "Terms.fgloss", "Other.ftm"]
    assert all(info.compress_type == zipfile.ZIP_DEFLATED for info in archive.infolist())
    counts = {name: len(list(ET.fromstring(archive.read(name)).iter("record"))) for name in archive.namelist()}
    assert counts == {"日本語_Mem.ftm": 2, "Terms.fgloss": 2, "Other.ftm": 0}
    assert (memory.id, glossary.id, other.id) == (1, 2, 3)


def test_all_zip_deduplicates_names_with_the_memory_id(store):
    first = store.create_memory({"name": "Same", "memtype": "m"})
    second = store.create_memory({"name": "Same", "memtype": "m"})
    third = store.create_memory({"name": "same", "memtype": "m"})  # names differ by case only: still a clash on Windows
    names = zipfile.ZipFile(io.BytesIO(export.all_zip(store))).namelist()
    assert names == ["Same.ftm", f"Same ({second.id}).ftm", f"same ({third.id}).ftm"]
    assert first.id == 1


def test_all_zip_of_an_empty_store_is_an_empty_archive(store):
    assert zipfile.ZipFile(io.BytesIO(export.all_zip(store))).namelist() == []


def test_file_names_cannot_escape_the_archive(store):
    store.create_memory({"name": "..\\..\\evil/x", "memtype": "m"})
    (name,) = zipfile.ZipFile(io.BytesIO(export.all_zip(store))).namelist()
    assert "/" not in name and "\\" not in name and not name.startswith("..")


# ---------------------------------------------------------------------------- file times


@pytest.mark.parametrize("when", [utc(1969, 7, 20, 20, 17, 40), utc(1970, 1, 2, 3, 4, 5), utc(2026, 6, 1, 12, 0, 0)])
def test_file_times_round_trip_through_the_felix_reader_in_the_same_zone(when, monkeypatch):
    """Written in local time and read back as local time. Where the platform has no local zone for
    the date (Windows, before 1970) both sides keep it as UTC, so it still round-trips exactly."""
    monkeypatch.undo()  # the real local-time conversion, as a server uses
    assert mem_parser.parse_felix_time(export.to_date(when)) == when


def test_a_time_the_platform_cannot_convert_is_written_as_utc(monkeypatch):
    def refuse(self, tz=None):
        raise OSError(22, "Invalid argument")

    class Unconvertible(datetime):
        astimezone = refuse

    monkeypatch.undo()
    assert export.to_date(Unconvertible(1969, 7, 20, 20, 17, 40, tzinfo=UTC)) == "1969/07/20 20:17:40"
