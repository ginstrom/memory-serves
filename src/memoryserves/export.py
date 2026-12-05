"""Export of memories and glossaries as Felix XML, TMX and ZIP (R10; replaces Memory Serves Exporter).

Every download, the web pages', API v1's and the command line's, comes from here. Ported from 2.1.3's
``memory.xml`` template and ``create_download_file``, ``download_tmx`` and ``TMX/writer.py``.

Text the store keeps but XML can't carry (the policy, see ``clean``):

- A surrogate pair held as two code points (2.x on a narrow Python build stored astral characters
  that way) is joined into the character.
- U+0000, a lone surrogate, U+FFFE and U+FFFF become U+FFFD, and a warning naming the memory and
  record goes to the server log. 2.x wrote a lone surrogate as invalid UTF-8; every XML parser refuses
  that. XML can't carry U+0000 at all, not even as a character reference.

Control characters are written as Felix's own writer does (data_converter.cpp ``init_char_conversion``):
literal ``&#N;`` text, which Felix doesn't decode when it loads. Felix does that for 1-31 and 127; here
LF and CR stay real characters (legal XML, and 2.x wrote them as they were), and TMX keeps TAB real too.
"""

import io
import logging
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import replace
from datetime import datetime
from urllib.parse import quote

from memoryserves import __version__
from memoryserves.model import Memory, Record, utc_now
from memoryserves.search import make_tmx_filename, make_xml_filename
from memoryserves.store import NotFound, Store
from memoryserves.tmx.writer import create_tmx
from memoryserves.web.language import get_code

FORMATS = ("felix", "tmx")
ALL_ZIP_NAME = "memory-serves-export.zip"
PAGE_SIZE = 1000  # records read from the store at a time
_CONTROL_CHARS = [*range(1, 10), 11, 12, *range(14, 32), 127]  # Felix writes 1-31 and 127 as &#N;; LF, CR stay
_NON_CHAR = re.compile("[\x00\ufffe\uffff]")  # U+0000 too: XML can't hold it, not even as &#0;
_RESERVED_NAME = re.compile(  # Microsoft: CON PRN AUX NUL, COM0-9 and LPT0-9 (also with superscript digits), CONIN$ CONOUT$
    r"(CON|PRN|AUX|NUL|(COM|LPT)[0-9\u00b9\u00b2\u00b3]|CONIN\$|CONOUT\$)", re.IGNORECASE)
logger = logging.getLogger(__name__)
_SURROGATE = re.compile("[\ud800-\udfff]")
_PAIR = re.compile("[\ud800-\udbff][\udc00-\udfff]")
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class LanguagesRequired(Exception):
    """A TMX needs source and target language codes that the memory doesn't give and the caller didn't pass."""


# ---------------------------------------------------------------------------- text


def _scrub(text: str) -> tuple[str, int]:
    """``text`` with surrogate pairs joined, and the number of characters replaced by U+FFFD."""
    if text.isascii():
        if "\x00" not in text:
            return text, 0
        return text.replace("\x00", "\ufffd"), text.count("\x00")
    text = _PAIR.sub(lambda m: m.group().encode("utf-16", "surrogatepass").decode("utf-16"), text)
    text, lone = _SURROGATE.subn("\ufffd", text)
    text, other = _NON_CHAR.subn("\ufffd", text)
    return text, lone + other


def clean(text: str) -> str:
    """``text`` that XML can hold: pairs joined into one character; U+0000, a lone surrogate, U+FFFE and
    U+FFFF replaced by U+FFFD."""
    return _scrub(text)[0]


def _clean_logged(text: str, where: str) -> str:
    text, replaced = _scrub(text)
    if replaced:
        logger.warning("Export replaced %d character(s) XML cannot hold (U+0000, lone surrogates, U+FFFE or U+FFFF) "
                       "with U+FFFD in %s", replaced, where)  # fmt: skip
    return text


MAX_LOGGED_RECORDS = 20  # warnings per export call; the rest are counted in one summary line


class _RecordCleaner:
    """``clean`` for records, logging the first ``MAX_LOGGED_RECORDS`` affected ones and then, at ``finish``,
    one summary line per memory with the total."""

    def __init__(self):
        self.affected: dict[int, int] = {}
        self.logged = 0

    def __call__(self, record: Record) -> Record:
        values = {}
        fields = []
        for name in ("source", "trans", "context", "created_by", "modified_by"):
            values[name], replaced = _scrub(getattr(record, name))
            if replaced:
                fields.append(name)
        if not fields:
            return replace(record, **values)  # a joined pair still changes the text
        self.affected[record.memory_id] = self.affected.get(record.memory_id, 0) + 1
        if self.logged < MAX_LOGGED_RECORDS:
            self.logged += 1
            logger.warning("Export replaced characters XML cannot hold (U+0000, lone surrogates, U+FFFE or U+FFFF) with "
                           "U+FFFD in memory %d, record %d: %s", record.memory_id, record.id, ", ".join(fields))
        return replace(record, **values)

    def finish(self) -> None:
        if sum(self.affected.values()) > MAX_LOGGED_RECORDS:
            for memory_id, count in self.affected.items():
                logger.warning("Export replaced characters XML cannot hold in %d records of memory %d "
                               "(the first %d are listed above)", count, memory_id, MAX_LOGGED_RECORDS)


def _file_name(name: str, memory_id: int) -> str:
    """A name that is one plain file name in any archive or folder, and not a reserved Windows name."""
    name = _UNSAFE_NAME.sub("_", _clean_logged(name, f"the file name of memory {memory_id}")).lstrip(".") or "_"
    if _RESERVED_NAME.fullmatch(name.partition(".")[0]):
        name = "_" + name
    return name


def replacer(text: str) -> str:
    """2.x ``cherrybase.replacer``: control characters 1-9 as ``&#N;`` text."""
    for code in _CONTROL_CHARS:
        text = text.replace(chr(code), f"&#{code};")
    return text


def cdata(text: str) -> str:
    """``text`` as one or more CDATA sections (a ``]]>`` inside is split)."""
    return "<![CDATA[" + replacer(text or "").replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _text_node(text: str) -> str:
    """``text`` for a plain element: control characters as ``&#N;`` text (like CDATA), then escaped."""
    return _esc(replacer(text))


def _esc(text) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _to_local(when: datetime) -> datetime:
    """Felix writes and reads file times in local time. A time the platform can't convert (Windows:
    before 1970; near year 1 or 9999) stays UTC, so it round-trips shifted by the zone offset."""
    try:
        return when.astimezone()
    except (OverflowError, OSError):
        return when


def to_date(when: datetime | None) -> str:
    """A Felix file time: ``YYYY/MM/DD hh:mm:ss`` in local time."""
    return _to_local(when or utc_now()).strftime("%Y/%m/%d %H:%M:%S")


# ---------------------------------------------------------------------------- records


def iter_records(store: Store, memory_id: int) -> Iterator[Record]:
    """Every record of the memory in id order, read ``PAGE_SIZE`` at a time."""
    offset = 0
    while True:
        page = store.list_records(memory_id, offset, PAGE_SIZE)
        yield from page
        if len(page) < PAGE_SIZE:
            return
        offset += len(page)


def _record_xml(record: Record) -> str:
    return "".join([
        "    <record>\n",
        f"        <id>{record.id}</id>\n",
        f"        <source>{cdata(record.source)}</source>\n",
        f"        <trans>{cdata(record.trans)}</trans>\n",
        f"        <context>{cdata(record.context)}</context>\n",
        f"        <date_created>{to_date(record.date_created)}</date_created>\n",
        f"        <last_modified>{to_date(record.last_modified)}</last_modified>\n",
        f"        <reliability>{record.reliability}</reliability>\n",
        f"        <validated>{'true' if record.validated else 'false'}</validated>\n",
        f"        <ref_count>{record.ref_count}</ref_count>\n",
        *(f"        <{tag}>{_text_node(value)}</{tag}>\n"  # Felix writes both as plain text, and only when set
          for tag, value in (("creator", record.created_by), ("modified_by", record.modified_by)) if value),
        "    </record>\n",
    ])  # fmt: skip


def felix_xml_bytes(records: Iterable[Record], *, is_memory: bool, creator: str, created_on: datetime | None,
                    where: str = "the file head") -> bytes:  # fmt: skip
    """A Felix memory (``is_memory``) or glossary file holding ``records`` in the order given."""
    body = []
    count = 0
    cleaner = _RecordCleaner()
    for record in records:
        body.append(_record_xml(cleaner(record)))
        count += 1
    cleaner.finish()
    head = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        "<!DOCTYPE memory >\n",
        f"<!-- Created by MemoryServes v {__version__} -->\n",
        "<memory>\n",
        "<head>\n",
        f"<creator>{_text_node(_clean_logged(creator, where))}</creator>\n",
        f"<created_on>{to_date(created_on)}</created_on>\n",
        "<creation_tool>MemoryServes</creation_tool>\n",
        f"<creation_tool_version>{__version__}</creation_tool_version>\n",
        f"<num_records>{count}</num_records>\n",
        "<locked>false</locked>\n",
        f"<is_memory>{'true' if is_memory else 'false'}</is_memory>\n",
        "</head>\n",
        "<records>\n",
    ]  # fmt: skip
    return "".join([*head, *body, "</records>\n", "</memory>\n"]).encode("utf-8")


def tmx_bytes(records: Iterable[Record], *, source_language: str, target_language: str) -> bytes:
    """A TMX 1.4 file of ``records`` (sorted by id)."""
    cleaner = _RecordCleaner()
    cleaned = [cleaner(r) for r in records]
    cleaner.finish()
    return create_tmx(cleaned, source_language=source_language, target_language=target_language)


# ---------------------------------------------------------------------------- memories


def _memory(store: Store, memory_id: int) -> Memory:
    memory = store.get_memory(memory_id)
    if memory is None:
        raise NotFound(f"There is no memory with ID {memory_id}.")
    return memory


def felix_xml(store: Store, memory_id: int) -> tuple[bytes, str]:
    """The memory's Felix XML file and its file name (``.ftm``, or ``.fgloss`` for a glossary).

    ``NotFound`` if there is no such memory.
    """
    memory = _memory(store, memory_id)
    is_memory = memory.memtype == "m"
    data = felix_xml_bytes(iter_records(store, memory.id), is_memory=is_memory, creator=memory.creator,
                           created_on=memory.created_on, where=f"the creator of memory {memory.id}")  # fmt: skip
    return data, _file_name(make_xml_filename(memory.name, is_memory), memory.id)


def tmx(store: Store, memory_id: int, src_code: str | None = None, trans_code: str | None = None) -> tuple[bytes, str]:
    """The memory's TMX file and its file name.

    The languages are the codes (or names) passed, else the memory's own. ``LanguagesRequired`` if
    either isn't one of ``web.language.LANG_CODES``. ``NotFound`` if there is no such memory.
    """
    memory = _memory(store, memory_id)
    source = get_code(src_code or memory.source_language)
    target = get_code(trans_code or memory.target_language)
    if not source or not target:
        raise LanguagesRequired("Choose the source and target languages for the TMX file.")
    data = tmx_bytes(iter_records(store, memory.id), source_language=source, target_language=target)
    return data, _file_name(make_tmx_filename(memory.name), memory.id)


def all_zip(store: Store) -> bytes:
    """One Felix XML file per memory and glossary in a ZIP; a clashing name gets `` (<id>)`` appended."""
    taken: set[str] = set()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for memory in store.list_memories():
            data, name = felix_xml(store, memory.id)
            if name.casefold() in taken:
                stem, dot, ext = name.rpartition(".")
                name = f"{stem} ({memory.id}){dot}{ext}"
            taken.add(name.casefold())
            archive.writestr(name, data)
    return out.getvalue()


# ---------------------------------------------------------------------------- HTTP


def download_headers(headers, filename: str, content_type: str = "application/xml") -> None:
    """Attachment headers (2.x ``set_download_headers``), with an RFC 6266 UTF-8 file name."""
    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace("?", "_").replace('"', "_")
    charset = "" if content_type == "application/zip" else "; charset=utf-8"
    headers["Content-Type"] = f"{content_type}{charset}"
    headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


