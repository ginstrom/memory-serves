"""Felix XML and TMX downloads for the web pages.

Ported from 2.1.3's ``memory.xml`` template, ``cherrybase.replacer``/``to_date`` and
``TMX/writer.py`` (on ElementTree instead of lxml). Step 08 moves this into ``export.py``.
"""

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from datetime import datetime

from memoryserves import __version__
from memoryserves.matching import _strip_tags as strip_tags
from memoryserves.model import Record, utc_now

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_CONTROL_CHARS = range(1, 10)  # 2.x cherrybase.replacer


def replacer(text: str) -> str:
    """2.x ``cherrybase.replacer``: control characters 1-9 as ``&#N;`` text."""
    for code in _CONTROL_CHARS:
        text = text.replace(chr(code), f"&#{code};")
    return text


def cdata(text: str) -> str:
    """``text`` as one or more CDATA sections (a ``]]>`` inside is split)."""
    return "<![CDATA[" + replacer(text or "").replace("]]>", "]]]]><![CDATA[>") + "]]>"


def to_date(when: datetime | None) -> str:
    """A Felix file time: local time, ``YYYY/MM/DD hh:mm:ss``."""
    when = when or utc_now()
    try:
        when = when.astimezone()
    except (OverflowError, OSError):  # local time unknown (Windows: before 1970; near year 1 or 9999)
        pass  # keep the stored zone (UTC)
    return when.strftime("%Y/%m/%d %H:%M:%S")


def _esc(text) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def felix_xml(records: Iterable[Record], *, is_memory: bool, creator: str, created_on: datetime | None) -> bytes:
    """A Felix memory (``is_memory``) or glossary file of ``records``, in id order."""
    records = sorted(records, key=lambda r: r.id)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!DOCTYPE memory >",
        f"<!-- Created by MemoryServes v {__version__} -->",
        "<memory>",
        "<head>",
        f"<creator>{_esc(creator)}</creator>",
        f"<created_on>{to_date(created_on)}</created_on>",
        "<creation_tool>MemoryServes</creation_tool>",
        f"<creation_tool_version>{__version__}</creation_tool_version>",
        f"<num_records>{len(records)}</num_records>",
        "<locked>false</locked>",
        f"<is_memory>{'true' if is_memory else 'false'}</is_memory>",
        "</head>",
        "<records>",
    ]
    for record in records:
        lines += [
            "    <record>",
            f"        <id>{record.id}</id>",
            f"        <source>{cdata(record.source)}</source>",
            f"        <trans>{cdata(record.trans)}</trans>",
            f"        <context>{cdata(record.context)}</context>",
            f"        <date_created>{to_date(record.date_created)}</date_created>",
            f"        <last_modified>{to_date(record.last_modified)}</last_modified>",
            f"        <reliability>{record.reliability}</reliability>",
            f"        <validated>{'true' if record.validated else 'false'}</validated>",
            f"        <ref_count>{record.ref_count}</ref_count>",
            "    </record>",
        ]
    lines += ["</records>", "</memory>", ""]
    return "\n".join(lines).encode("utf-8", "surrogatepass")


def _tmx_time(when: datetime | None) -> str:
    return (when or utc_now()).strftime("%Y%m%dT%H%M%SZ")


def _tmx_text(text: str) -> str:
    """2.x TMX ``replace``: tags stripped; control characters as ``&#N;`` text."""
    text = strip_tags(text or "")
    for code in [*range(1, 9), *range(10, 32)]:
        text = text.replace(chr(code), f"&#{code};")
    return text


def tmx(records: Iterable[Record], *, source_language: str, target_language: str) -> bytes:
    """A TMX 1.4 file of ``records`` (2.x ``TMX.writer.create_tmx``)."""
    root = ET.Element("tmx", {"version": "1.4"})
    ET.SubElement(root, "header", {
        "creationtoolversion": "1.0.0", "datatype": "html", "segtype": "sentence", "adminlang": "EN-US",
        "srclang": source_language, "o-tmf": "Felix", "creationtool": "Felix",
    })  # fmt: skip
    body = ET.SubElement(root, "body")
    for record in sorted(records, key=lambda r: r.id):
        tu = ET.SubElement(body, "tu", {
            "tuid": str(record.id), "creationid": record.created_by, "srclang": source_language,
            "usagecount": str(record.ref_count), "creationdate": _tmx_time(record.date_created),
            "changedate": _tmx_time(record.last_modified), "changeid": record.modified_by,
        })  # fmt: skip
        for lang, text in ((source_language, record.source), (target_language, record.trans)):
            tuv = ET.SubElement(tu, "tuv", {XML_LANG: lang})
            ET.SubElement(tuv, "seg").text = _tmx_text(text)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def download_headers(headers, filename: str, content_type: str = "application/xml") -> None:
    """Attachment headers (2.x ``set_download_headers``), with an RFC 6266 UTF-8 file name."""
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace("?", "_").replace('"', "_")
    headers["Content-Type"] = f"{content_type}; charset=utf-8"
    headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
