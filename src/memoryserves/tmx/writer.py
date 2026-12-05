"""TMX 1.4 files from records (2.1.3's ``TMX/writer.py``, on ElementTree)."""

import xml.etree.ElementTree as ET
from collections.abc import Iterable

from memoryserves.matching import _strip_tags as strip_tags
from memoryserves.model import Record, utc_now
from memoryserves.tmx import XML_LANG


def tmx_time(when) -> str:
    return (when or utc_now()).strftime("%Y%m%dT%H%M%SZ")


_CONTROLS = [*range(1, 9), 11, 12, *range(14, 32), 127]


def control_text(text: str) -> str:
    """Control characters XML can't hold (all but TAB, LF and CR) as ``&#N;`` text."""
    for code in _CONTROLS:
        text = text.replace(chr(code), f"&#{code};")
    return text


def tmx_text(text: str) -> str:
    """Tags stripped (2.x); control characters except TAB, LF and CR as ``&#N;`` text, as Felix's own
    writer does (those three are legal in XML and stay real)."""
    return control_text(strip_tags(text or ""))


def create_tmx(records: Iterable[Record], *, source_language: str, target_language: str) -> bytes:
    """A TMX file (UTF-8 bytes) of ``records`` in id order."""
    root = ET.Element("tmx", {"version": "1.4"})
    ET.SubElement(root, "header", {
        "creationtoolversion": "1.0.0", "datatype": "html", "segtype": "sentence", "adminlang": "EN-US",
        "srclang": source_language, "o-tmf": "Felix", "creationtool": "Felix",
    })  # fmt: skip
    body = ET.SubElement(root, "body")
    for record in sorted(records, key=lambda r: r.id):
        tu = ET.SubElement(body, "tu", {
            "tuid": str(record.id), "creationid": control_text(record.created_by), "srclang": source_language,
            "usagecount": str(record.ref_count), "creationdate": tmx_time(record.date_created),
            "changedate": tmx_time(record.last_modified), "changeid": control_text(record.modified_by),
        })  # fmt: skip
        for lang, text in ((source_language, record.source), (target_language, record.trans)):
            tuv = ET.SubElement(tu, "tuv", {XML_LANG: lang})
            ET.SubElement(tuv, "seg").text = tmx_text(text)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
