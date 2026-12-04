"""Parse Felix memory and glossary files (``.ftm``, ``.fgloss``, ``.xml``) for upload and merge.

Ported from 2.1.3's ``mem_parser.py``, on the standard library's ElementTree instead of lxml
(which is not a dependency). The parser never fetches external entities, and expat refuses
entity-expansion bombs. 2.x fell back to lxml's forgiving HTML soup parser for files with
control characters, which kept them as characters. Here they are swapped for private-use
placeholders, the file is parsed again, and the placeholders turn back into the characters.
"""

import logging
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import IO

logger = logging.getLogger(__name__)

_CONTROL_CHARS = [code for code in range(1, 32) if code not in (9, 10, 13)]
_PLACEHOLDER_BASE = 0xF0000  # Supplementary Private Use Area-A: never in Felix text
_RESTORE = {_PLACEHOLDER_BASE + code: code for code in _CONTROL_CHARS}

RECORD_FIELDS = (
    "source", "trans", "context", "created_by", "modified_by", "date_created", "last_modified",
    "reliability", "validated", "ref_count",
)  # fmt: skip


class MemoryFileError(ValueError):
    """The upload is not a Felix memory or glossary file."""


def e2d(element) -> dict[str, str]:
    """An element's children as ``{tag: text}``; ``creator`` becomes ``created_by``."""
    d = {}
    for child in list(element):
        tag = child.tag
        if not isinstance(tag, str):
            continue  # comments, processing instructions
        if tag == "creator":
            tag = "created_by"
        d[tag] = (child.text or "").translate(_RESTORE)
    return d


def _replace_control_chars(data: bytes) -> bytes:
    """XML forbids these characters even as ``&#N;``; ``e2d`` turns the placeholders back."""
    for code in _CONTROL_CHARS:
        data = data.replace(bytes([code]), chr(_PLACEHOLDER_BASE + code).encode("utf-8"))
    return data


def get_root(xml_fp: IO[bytes]) -> ET.Element:
    """The parsed file. ``MemoryFileError`` if it isn't well-formed XML even after replacing
    control characters."""
    data = xml_fp.read()
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        return ET.fromstring(data)
    except ET.ParseError as first:
        logger.info("XML parse error (%s); retrying with control characters replaced", first)
        try:
            return ET.fromstring(_replace_control_chars(data))
        except ET.ParseError as exc:
            raise MemoryFileError(f"Not a Felix memory or glossary file: {exc}") from exc


def get_head(root: ET.Element) -> dict[str, str]:
    """The ``<head>`` element (TM metadata) as a dict; empty if there is none."""
    head = root if root.tag == "head" else root.find(".//head")
    return e2d(head) if head is not None else {}


def get_records(root: ET.Element) -> Iterator[dict[str, str]]:
    """Every ``<record>`` as a dict."""
    for record in root.iter("record"):
        yield e2d(record)


def parse_felix_time(text: str | None) -> datetime | None:
    """A Felix file time (``YYYY/MM/DD hh:mm:ss``, local time) as aware UTC; None if unparsable."""
    if not text:
        return None
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            when = datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
        try:
            return when.astimezone().astimezone(UTC).replace(microsecond=0)
        except (OverflowError, OSError):
            # Local time is unknown here (Windows: before 1970; anywhere: near year 1 or 9999),
            # so take the time as UTC rather than lose it.
            return when.replace(tzinfo=UTC, microsecond=0)
    return None


def record_fields(record: dict[str, str]) -> dict:
    """Store fields for a record read from a file. Bad numbers and times are dropped."""
    fields: dict = {}
    for name in ("source", "trans", "context", "created_by", "modified_by"):
        if name in record:
            fields[name] = record[name] or ""
    for name in ("date_created", "last_modified"):
        when = parse_felix_time(record.get(name))
        if when is not None:
            fields[name] = when
    for name in ("reliability", "ref_count"):
        try:
            value = int(record.get(name, ""))
        except ValueError:
            continue
        if name == "reliability":
            value = min(max(value, 0), 9)
        fields[name] = value
    if "validated" in record:
        fields["validated"] = record["validated"].strip().lower() == "true"
    return fields
