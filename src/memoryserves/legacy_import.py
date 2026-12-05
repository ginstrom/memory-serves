"""Import of Memory Serves 2.x data (contract C8, design 5.2.4).

2.x kept its data in ``data.pk``, a Python 2 ``cPickle`` (protocol 2) of
``{"memories", "users", "log", "next_id"}`` written by ``dataloader.do_save``, or, before that,
in ``data.db``, a SQLAlchemy SQLite file. Its preferences were in ``prefs.pickle`` (protocol 0,
written in Windows text mode by ``settings.serialize_prefs``) in the default data folder.

**Never ``pickle.load``.** ``loads`` uses a restricted unpickler that resolves only the classes
2.x put in those files; anything else raises ``pickle.UnpicklingError``.
"""

import contextlib
import io
import logging
import os
import pickle
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from memoryserves.auth import PRIVILEGES, ROLES
from memoryserves.model import (
    LogEntry,
    Memory,
    Record,
    User,
    format_time,
    parse_validated,
    utc_now,
)
from memoryserves.store import Store

__all__ = [
    "ImportReport", "LegacyData", "LegacyImportError", "LegacyRecord", "banner", "legacy_time", "loads",
    "memory_from_2x", "parse_pickled", "read_pickle", "read_sqlite", "record_from_2x", "run",
]  # fmt: skip

logger = logging.getLogger(__name__)


class LegacyImportError(Exception):
    """The 2.x data could not be imported. Nothing was written."""


# ---------------------------------------------------------------------------- restricted unpickler


class LegacyRecord:
    """Stands in for 2.x ``model.MemoryRecord``. Pickles hold its state as ``(None, fields)``."""

    __slots__ = ("fields",)

    def __init__(self, fields: dict | None = None):
        self.fields = fields if fields is not None else {}

    def __setstate__(self, state):
        if isinstance(state, tuple) and len(state) == 2:  # (__dict__, slots), from __getstate__
            state = state[1]
        if not isinstance(state, dict):
            raise pickle.UnpicklingError(f"MemoryRecord state is a {type(state).__name__}, not a dict")
        self.fields = state

    def __repr__(self):
        return f"LegacyRecord({self.fields!r})"


def _allowed_globals() -> dict[tuple[str, str], Any]:
    import copyreg
    import datetime

    allowed: dict[tuple[str, str], Any] = {
        ("model", "MemoryRecord"): LegacyRecord,
        ("MemoryServes.model", "MemoryRecord"): LegacyRecord,
        ("datetime", "datetime"): datetime.datetime,
        ("datetime", "date"): datetime.date,
        ("copy_reg", "_reconstructor"): copyreg._reconstructor,
        ("copyreg", "_reconstructor"): copyreg._reconstructor,
    }
    for name, cls in (("object", object), ("dict", dict), ("list", list), ("set", set), ("tuple", tuple)):
        allowed["__builtin__", name] = cls
        allowed["builtins", name] = cls
    return allowed


_ALLOWED = _allowed_globals()


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        try:
            return _ALLOWED[module, name]
        except KeyError:
            raise pickle.UnpicklingError(f"2.x data refers to {module}.{name}, which is not allowed") from None

    def persistent_load(self, pid):
        raise pickle.UnpicklingError("2.x data has a persistent id, which is not allowed")


def _text(raw: bytes) -> str:
    """A 2.x byte string as text: UTF-8 (as 2.x ``make_unicode``), else Latin-1."""
    try:
        return raw.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _decoded(value):
    """``value`` with every byte string (2.x ``str``) turned into text, recursively."""
    if isinstance(value, bytes):
        return _text(value)
    if isinstance(value, dict):
        return {_decoded(k): _decoded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decoded(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_decoded(v) for v in value)
    if isinstance(value, set | frozenset):
        return {_decoded(v) for v in value}
    if isinstance(value, LegacyRecord):
        value.fields = _decoded(value.fields)
    return value


def loads(data: bytes, *, text_mode: bool = False, decode: bool = True):
    """Unpickle 2.x data with the restricted unpickler; every string comes back as ``str``.

    Python 2 ``str`` values are read as bytes (``encoding="bytes"``, which also keeps the
    ``datetime`` states intact) and then decoded by ``_text``. ``text_mode`` undoes Windows text
    mode (``\\r\\n`` back to ``\\n``) for a protocol 0 file written with ``open(name, "w")``.
    With ``decode=False`` byte strings stay bytes.
    """
    if text_mode and not data.startswith(b"\x80"):
        data = data.replace(b"\r\n", b"\n")
    try:
        value = _RestrictedUnpickler(io.BytesIO(data), encoding="bytes").load()
        return _decoded(value) if decode else value
    except pickle.UnpicklingError:
        raise
    except Exception as exc:  # malformed data, a bad state for an allowed class, or a cycle
        raise pickle.UnpicklingError(f"not a readable 2.x pickle: {exc!r}") from exc


# ---------------------------------------------------------------------------- the report (C8)


@dataclass(frozen=True)
class ImportReport:
    source: Literal["data.pk", "data.db"]
    memories: int
    glossaries: int
    records: int
    users: int
    imported_at: datetime
    anon_site_admin: bool = False  # the imported privileges give anon site_admin (kept; the banner warns)

    def as_setting(self) -> dict:
        """The ``legacy_import_report`` setting."""
        return {
            "source": self.source,
            "memories": self.memories,
            "glossaries": self.glossaries,
            "records": self.records,
            "users": self.users,
            "imported_at": format_time(self.imported_at),
            "anon_site_admin": self.anon_site_admin,
        }

    def banner(self) -> str:
        return banner(self.as_setting())


BANNER = (
    "Imported {memories} memories, {glossaries} glossaries, {records} records and {users} users "
    "from Memory Serves 2.x on {date}. The original files were not changed."
)
ANON_SITE_ADMIN_NOTE = (
    " Warning: the 2.x permissions, which were kept, gave anonymous visitors (the anon role) the site_admin "
    "privilege, so anyone who can reach this server can administer it. Review them on the Permissions page "
    "(Users > Permissions)."
)


def banner(report: Mapping[str, Any] | None, anon_site_admin: bool | None = None) -> str | None:
    """The C8 banner text for a ``legacy_import_report`` setting, or None without one. It ends with
    ``ANON_SITE_ADMIN_NOTE`` when ``anon_site_admin`` is true; None (the log and the CLI summary) means
    the report's import-time flag. The home page passes whether anon has site_admin now."""
    if not report:
        return None
    text = BANNER.format(
        memories=report.get("memories", 0),
        glossaries=report.get("glossaries", 0),
        records=report.get("records", 0),
        users=report.get("users", 0),
        date=str(report.get("imported_at", ""))[:10],
    )
    if anon_site_admin is None:
        anon_site_admin = bool(report.get("anon_site_admin"))
    return text + ANON_SITE_ADMIN_NOTE if anon_site_admin else text


# ---------------------------------------------------------------------------- reading 2.x files

PICKLE_NAME = "data.pk"
SQLITE_NAME = "data.db"
PREFS_NAME = "prefs.pickle"

_PRIVILEGE_KEYS = ("site_admin", "tm_create", "tm_read", "tm_update", "tm_delete",
                   "rec_create", "rec_read", "rec_update", "rec_delete")  # fmt: skip


def default_prefs_2x() -> dict:
    """2.x ``settings.get_default_prefs`` (without ``data_folder``): every role, every privilege."""
    return {
        "normalize_case": True,
        "normalize_hira": True,
        "normalize_width": True,
        "show_systray_icon": True,
        "one_trans_per_source": False,
        "user_privs": {role: dict.fromkeys(_PRIVILEGE_KEYS, True) for role in ("anon", "guest", "user", "admin")},
    }


PATH_ENCODING = "mbcs"  # the Windows ANSI code page, which 2.x used for byte-string paths


def path_text(raw: bytes) -> str:
    """A 2.x byte-string path as text: the ANSI code page (cp932 on Japanese Windows), else as ``_text``."""
    try:
        return raw.decode(PATH_ENCODING)
    except (UnicodeDecodeError, LookupError):  # undecodable, or no "mbcs" codec off Windows
        return _text(raw)


def read_prefs(data_folder: Path) -> dict:
    """2.x preferences: the defaults, updated (top level only, as 2.x did) from ``prefs.pickle``.

    A byte-string ``data_folder`` is decoded with ``path_text``; every other string as ``_text``.
    """
    prefs = default_prefs_2x()
    path = Path(data_folder) / PREFS_NAME
    if path.is_file():
        raw = loads(path.read_bytes(), text_mode=True, decode=False)
        if not isinstance(raw, dict):
            raise pickle.UnpicklingError(f"{path} holds a {type(raw).__name__}, not a dict")
        folder = raw.get(b"data_folder", raw.get("data_folder"))
        try:
            loaded = _decoded(raw)
        except Exception as exc:  # a cycle
            raise pickle.UnpicklingError(f"{path} is not a readable 2.x pickle: {exc!r}") from exc
        if isinstance(folder, bytes):
            loaded["data_folder"] = path_text(folder)
        prefs.update(loaded)
    return prefs


def find_source(data_folder: Path, prefs: Mapping[str, Any]) -> Path | None:
    """The 2.x data file to import, or None.

    2.x saved ``data.pk`` in its preferences' ``data_folder`` and kept ``data.db`` in the default
    folder (``loc.get_data_file``). ``data.pk`` wins over ``data.db``; each is looked for in the
    folder 2.x used for it first, then in the other.
    """
    data_folder = Path(data_folder)
    folders = [data_folder]
    configured = prefs.get("data_folder")
    if isinstance(configured, str) and configured and Path(configured).is_dir() and Path(configured) != data_folder:
        folders.insert(0, Path(configured))
    for folder in folders:
        if (folder / PICKLE_NAME).is_file():
            return folder / PICKLE_NAME
    for folder in reversed(folders):
        if (folder / SQLITE_NAME).is_file():
            return folder / SQLITE_NAME
    return None


@dataclass
class LegacyData:
    """2.x data as plain dicts, before mapping: what ``data.pk`` or ``data.db`` held."""

    memories: list[dict] = field(default_factory=list)  # each with "id" and "records" (a list of dicts)
    users: list[dict] = field(default_factory=list)
    log: list[dict] = field(default_factory=list)
    orphans: list[dict] = field(default_factory=list)  # data.db records naming a memory that doesn't exist
    next_id: int = 0  # data.pk: the next record id 2.x would have given (it never reused one)


def _record_fields(raw, memory_id) -> dict:
    if isinstance(raw, LegacyRecord):
        fields = dict(raw.fields)
    elif isinstance(raw, dict):  # 2.x dataloader.massage_records accepted dicts too
        fields = dict(raw)
    else:
        raise TypeError(f"memory {memory_id} has a record of type {type(raw).__name__}")
    return fields


def read_pickle(path: Path) -> LegacyData:
    data = loads(Path(path).read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("memories"), dict):
        raise TypeError(f"{path} is not a Memory Serves 2.x data file")
    return parse_pickled(data)


def parse_pickled(data: dict) -> LegacyData:
    """The memories (with their records), users and log of an unpickled ``data.pk``."""
    result = LegacyData()
    for key, mem in data["memories"].items():
        if not isinstance(mem, dict):
            raise TypeError(f"memory {key!r} is a {type(mem).__name__}, not a dict")
        memory_id = int(key)  # 2.x looked memories up by this key (connection strings name it)
        records = mem.get("records") or {}
        values = records.values() if isinstance(records, dict) else records
        result.memories.append({**mem, "id": memory_id, "records": [_record_fields(r, memory_id) for r in values]})
    users = data.get("users") or {}
    for key, user in (users.items() if isinstance(users, dict) else enumerate(users)):
        if not isinstance(user, dict):
            raise TypeError(f"user {key!r} is a {type(user).__name__}, not a dict")
        result.users.append({"id": key, **user})
    result.log = [entry for entry in (data.get("log") or []) if isinstance(entry, dict)]
    result.next_id = _int(data.get("next_id"))
    return result


def read_sqlite(path: Path) -> LegacyData:
    """The older SQLAlchemy ``data.db``, opened read-only so it can't change."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.text_factory = bytes

        def rows(table: str) -> list[dict]:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                return []
            cur = con.execute(f'SELECT * FROM "{table}" ORDER BY id')
            names = [d[0] for d in cur.description]
            return [{n: _text(v) if isinstance(v, bytes) else v for n, v in zip(names, row, strict=True)} for row in cur]

        result = LegacyData()
        by_id = {}
        for mem in rows("memories"):
            mem["records"] = []
            by_id[mem["id"]] = mem
            result.memories.append(mem)
        for rec in rows("records"):
            mem = by_id.get(rec.get("memory_id"))
            if mem is None:
                result.orphans.append(rec)
            else:
                mem["records"].append(rec)
        result.users = rows("users")
        result.log = rows("log")
    finally:
        con.close()
    return result


# ---------------------------------------------------------------------------- mapping to C2


def _str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return _text(value)
    return value if isinstance(value, str) else str(value)


_SAFE_LOCAL = datetime(2000, 1, 1)  # astimezone() fails before 1970 on Windows; its offset stands in


def legacy_time(value) -> datetime | None:
    """A 2.x time as aware UTC, whole seconds; None if there is none or it can't be read.

    2.x times are naive server-local times (``datetime``, SQLite text, 2.x ``"Y/m/d H:M:S"``
    text, or a time tuple, which 2.x ``massage_dates`` also accepted).
    """
    if value is None or value == "":
        return None
    when = None
    if isinstance(value, datetime):
        when = value
    elif isinstance(value, date):
        when = datetime(value.year, value.month, value.day)
    elif isinstance(value, tuple | list) and len(value) >= 3:
        try:
            when = datetime(*(int(v) for v in value[:6]))
        except (TypeError, ValueError):
            when = None
    elif isinstance(value, str):
        for parse in (lambda s: datetime.strptime(s, "%Y/%m/%d %H:%M:%S"), datetime.fromisoformat):
            try:
                when = parse(value.strip())
                break
            except ValueError:
                continue
    if when is None:
        logger.warning("Legacy import: can't read the time %r; left empty", value)
        return None
    if when.tzinfo is None:
        try:
            when = when.astimezone()  # naive = this computer's local time
        except (OSError, OverflowError, ValueError):  # before 1970 on Windows
            when = when.replace(tzinfo=_SAFE_LOCAL.astimezone().tzinfo)
    try:
        return when.astimezone(UTC).replace(microsecond=0)
    except (OSError, OverflowError, ValueError):  # e.g. year 1 east of UTC: before datetime.min in UTC
        logger.warning("Legacy import: the time %r is outside the range of UTC times; left empty", value)
        return None


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# The kinds of repair, as (singular, plural) for the summary log entry, in its order.
REPAIRS = {
    "empty": ("record without a source or translation skipped", "records without a source or translation skipped"),
    "duplicate": ("record with a repeated key skipped", "records with a repeated key skipped"),
    "orphan": ("record without a memory skipped", "records without a memory skipped"),
    "record_id": ("record id replaced", "record ids replaced"),
    "memory_name": ("memory renamed", "memories renamed"),
    "memtype": ("memory type changed", "memory types changed"),
    "user": ("user skipped", "users skipped"),
    "role": ("user role changed", "user roles changed"),
}
SUMMARY = "Repairs made by the 2.x import:"


class _Mapper:
    """Turns ``LegacyData`` into C2 rows, repairing what 2.x allowed and 3.0 doesn't."""

    def __init__(self, one_trans: bool):
        self.one_trans = one_trans
        self.notes: list[str] = []  # becomes the import's log entries
        self.counts = dict.fromkeys(REPAIRS, 0)

    def note(self, kind: str, message: str) -> None:
        logger.warning("Legacy import: %s", message)
        self.counts[kind] += 1
        self.notes.append(message)

    def summary(self) -> str:
        """One log entry counting every kind of repair."""
        if not any(self.counts.values()):
            return f"{SUMMARY} none were needed."
        parts = [f"{n} {REPAIRS[kind][n != 1]}" for kind, n in self.counts.items()]
        return f"{SUMMARY} {', '.join(parts)}."

    def memory(self, mem: dict) -> Memory:
        memtype = _str(mem.get("memtype")) or "m"
        if memtype not in ("m", "g"):
            self.note("memtype", f"memory {mem['id']} has type {memtype!r}; imported as a memory")
            memtype = "m"
        name = _str(mem.get("name"))
        if not name:
            name = f"Memory {mem['id']}"
            self.note("memory_name", f"memory {mem['id']} has no name; named {name!r}")
        return Memory(
            id=int(mem["id"]), name=name, memtype=memtype, creator=_str(mem.get("creator")),
            created_on=legacy_time(mem.get("created_on")), client=_str(mem.get("client")),
            source_language=_str(mem.get("source_language")), target_language=_str(mem.get("target_language")),
            notes=_str(mem.get("notes")), modified_by=_str(mem.get("modified_by")),
            modified_on=legacy_time(mem.get("modified_on")),
        )  # fmt: skip

    def record(self, rec: dict, memory_id: int) -> Record:
        return Record(
            id=_int(rec.get("id")), memory_id=memory_id, source=_str(rec.get("source")), trans=_str(rec.get("trans")),
            context=_str(rec.get("context")), created_by=_str(rec.get("created_by")),
            modified_by=_str(rec.get("modified_by")), date_created=legacy_time(rec.get("date_created")),
            last_modified=legacy_time(rec.get("last_modified")),
            reliability=min(9, max(0, _int(rec.get("reliability")))),
            validated=parse_validated(rec.get("validated")), ref_count=max(0, _int(rec.get("ref_count"))),
        )  # fmt: skip

    def records(self, data: LegacyData) -> list[Record]:
        """Every record with a valid key; ids repaired; one per key (the latest modified)."""
        records = []
        for rec in data.orphans:
            self.note("orphan", f"record {rec.get('id')} names memory {rec.get('memory_id')}, which doesn't exist; skipped")
        for mem in data.memories:
            for raw in mem["records"]:
                rec = self.record(raw, int(mem["id"]))
                if not rec.source or not rec.trans:
                    self.note("empty", f"record {rec.id} in memory {rec.memory_id} has an empty source or translation; skipped")
                    continue
                records.append(rec)
        kept: dict[tuple, Record] = {}
        for rec in records:
            key = (rec.memory_id, rec.source) if self.one_trans else (rec.memory_id, rec.source, rec.trans)
            other = kept.get(key)
            if other is None:
                kept[key] = rec
                continue
            newer, older = (rec, other) if self._newer(rec, other) else (other, rec)
            kept[key] = newer
            self.note("duplicate", f"record {older.id} in memory {older.memory_id} has the same key as record {newer.id}, "
                      f"which was modified later; skipped")  # fmt: skip
        result = sorted(kept.values(), key=lambda r: (r.memory_id, r.id))
        seen: set[int] = set()
        next_id = max(max((r.id for r in result), default=0) + 1, data.next_id)
        for rec in result:
            if rec.id <= 0 or rec.id in seen:
                self.note("record_id", f"record {rec.id} in memory {rec.memory_id} has a missing or repeated id; given id {next_id}")
                rec.id, next_id = next_id, next_id + 1
            seen.add(rec.id)
        return result

    @staticmethod
    def _newer(a: Record, b: Record) -> bool:
        floor = datetime.min.replace(tzinfo=UTC)
        return (a.last_modified or floor, a.id) > (b.last_modified or floor, b.id)

    def users(self, data: LegacyData) -> list[User]:
        users: list[User] = []
        names: set[str] = set()
        for raw in sorted(data.users, key=lambda u: _int(u.get("id"))):
            name = _str(raw.get("name"))
            user_id = _int(raw.get("id"))
            if not name or name in names or user_id <= 0:
                self.note("user", f"user {user_id} ({name!r}) has a missing or repeated name or id; skipped")
                continue
            role = _str(raw.get("role"))
            if role not in ROLES:
                self.note("role", f"user {name!r} has the unknown role {role!r}; imported as 'user'")
                role = "user"
            names.add(name)
            users.append(User(id=user_id, name=name, role=role, password_hash="md5$" + _str(raw.get("password")).lower(),
                              ip=_str(raw.get("ip"))))  # fmt: skip
        return users

    @staticmethod
    def log(data: LegacyData) -> list[LogEntry]:
        return [
            LogEntry(id=i, severity=_str(e.get("severity")) or "info", at=legacy_time(e.get("when")),
                     message=_str(e.get("message")), user=_str(e.get("user")))
            for i, e in enumerate(data.log, start=1)
        ]  # fmt: skip


def record_from_2x(fields: Mapping[str, Any], memory_id: int) -> Record:
    """One 2.x record (``MemoryRecord`` state or a ``data.db`` row) as a C2 ``Record`` in
    memory ``memory_id``. Text and times are converted; keys and ids are checked by ``run``."""
    return _Mapper(one_trans=False).record(dict(fields), memory_id)


def memory_from_2x(fields: Mapping[str, Any]) -> Memory:
    """One 2.x memory (a ``data.pk`` memory dict or a ``data.db`` row, with ``id``) as a C2 ``Memory``."""
    return _Mapper(one_trans=False).memory(dict(fields))


def privileges_from(user_privs) -> dict[str, dict[str, bool]]:
    """2.x ``user_privs`` filled out to every C4 role and privilege; anything missing is False."""
    user_privs = user_privs if isinstance(user_privs, dict) else {}
    result = {}
    for role in ROLES:
        granted = user_privs.get(role)
        granted = granted if isinstance(granted, dict) else {}
        result[role] = {priv: bool(granted.get(priv, False)) for priv in PRIVILEGES}
    return result


# ---------------------------------------------------------------------------- run (C8)


def remove_db(path: Path) -> None:
    """Delete the SQLite file ``path`` and its -wal, -shm and -journal files, if there."""
    for name in (path, Path(f"{path}-wal"), Path(f"{path}-shm"), Path(f"{path}-journal")):
        name.unlink(missing_ok=True)


def run(data_folder: Path, store_path: Path) -> ImportReport | None:
    """Import 2.x data from ``data_folder`` into a new store at ``store_path`` (contract C8).

    Returns None if there is no 2.x data. Otherwise the store is written to
    ``store_path.with_suffix(".db.importing")`` and renamed when complete. On any failure this
    raises ``LegacyImportError``, removes the partial file and leaves ``store_path`` absent. The
    2.x files are only read: never written, renamed or deleted.
    """
    data_folder, store_path = Path(data_folder), Path(store_path)
    try:
        prefs = read_prefs(data_folder)
    except Exception as exc:
        raise LegacyImportError(f"Could not read the 2.x preferences in {data_folder}: {exc}") from exc
    source = find_source(data_folder, prefs)
    if source is None:
        return None
    if store_path.exists():
        raise LegacyImportError(f"{store_path} already exists; the 2.x data was not imported into it")
    importing = store_path.with_suffix(".db.importing")
    store = None
    try:
        remove_db(importing)  # a stale one from a crash
        data = read_pickle(source) if source.name == PICKLE_NAME else read_sqlite(source)
        one_trans = bool(prefs.get("one_trans_per_source"))
        mapper = _Mapper(one_trans)
        memories = [mapper.memory(m) for m in data.memories]
        records = mapper.records(data)
        users = mapper.users(data)
        log = mapper.log(data)
        privileges = privileges_from(prefs.get("user_privs"))
        report = ImportReport(
            source=source.name, memories=sum(m.memtype == "m" for m in memories),
            glossaries=sum(m.memtype == "g" for m in memories), records=len(records), users=len(users),
            imported_at=utc_now(), anon_site_admin=privileges["anon"]["site_admin"],
        )  # fmt: skip
        next_log_id = len(log) + 1
        for note in [*mapper.notes, mapper.summary(), f"{report.banner()} Source: {source}"]:
            log.append(LogEntry(id=next_log_id, severity="info", at=report.imported_at, message=note, user=""))
            next_log_id += 1
        settings = {
            "normalize_case": bool(prefs.get("normalize_case")),
            "normalize_width": bool(prefs.get("normalize_width")),
            "normalize_hira": bool(prefs.get("normalize_hira")),
            "one_trans_per_source": one_trans,
            "show_systray_icon": bool(prefs.get("show_systray_icon", True)),
            "privileges": privileges,
            "data_folder": str(store_path.parent),
            "legacy_import_report": report.as_setting(),
        }
        store = Store.open(importing)
        last_record_id = max(max((r.id for r in records), default=0), data.next_id - 1)
        store.bulk_load(memories, records, users, settings, log, last_record_id=last_record_id)
        store.close()
        store = None
        wal, shm = Path(f"{importing}-wal"), Path(f"{importing}-shm")
        if wal.exists() and wal.stat().st_size:  # closing the last connection checkpoints it
            raise LegacyImportError(f"{importing} was not checkpointed")
        wal.unlink(missing_ok=True)
        shm.unlink(missing_ok=True)
        os.replace(importing, store_path)
    except Exception as exc:
        if store is not None:
            store.close()
        with contextlib.suppress(OSError):
            remove_db(importing)
        if isinstance(exc, LegacyImportError):
            raise
        raise LegacyImportError(f"Could not import the Memory Serves 2.x data in {source}: {exc}") from exc
    return report
