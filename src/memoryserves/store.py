"""SQLite store (contract C2, design 5.2.2).

One ``Store`` per data file. Each thread gets its own SQLite connection (WAL,
``synchronous=FULL``, foreign keys on). Every mutating method takes the process-wide write lock,
runs one ``BEGIN IMMEDIATE`` transaction and commits before it returns, so an acknowledged write
survives a crash. Reads don't take the write lock.

Record keys are ``(source, trans)``, or ``source`` alone while the setting
``one_trans_per_source`` is on. They are checked here, inside the writer's transaction, not by a
SQL constraint, because the mode can change at runtime. Keys compare the raw text (case- and
whitespace-sensitive); the normalized forms are only for matching. Lookups use the
``records_key`` index on ``(memory_id, source)``. Because the check reads the database inside a
``BEGIN IMMEDIATE`` transaction, it also holds for writes made through another Store or process.

The match cache holds ``(record_id, source_cmp, trans_cmp)`` per memory, built on first use and
updated after every committed record write. It has its own lock, which a writer takes only after
its commit and only briefly. A cache is built (read and normalized) without that lock; a write
committed during the build is queued on it and applied when the build installs the cache (cache
updates are idempotent), so neither writers nor readers of other memories wait for a build.

Text that UTF-8 cannot hold (lone surrogates, which Felix's UTF-16 strings and
``matching.normalize`` can produce) is stored as a BLOB of its ``surrogatepass`` UTF-8 bytes and
decoded back on read. Every other string is stored as TEXT. A given string always gets the same
form, so key lookups by equality still work.
"""

import json
import sqlite3
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from memoryserves import settings as prefs
from memoryserves.model import (
    ROLES,
    LogEntry,
    Memory,
    Record,
    User,
    format_time,
    parse_time,
    parse_validated,
    utc_now,
)

__all__ = ["KeyConflict", "NotFound", "Store"]

SCHEMA_VERSION = 1

# Design 5.2.2 (with the maintainer's 2026-12-02 changes: memories and users AUTOINCREMENT,
# records_key).
_SCHEMA = (
    "CREATE TABLE schema_version (version INTEGER NOT NULL)",
    """CREATE TABLE memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, memtype TEXT NOT NULL CHECK (memtype IN ('m','g')),
  creator TEXT, created_on TEXT, client TEXT, source_language TEXT, target_language TEXT,
  notes TEXT, modified_by TEXT, modified_on TEXT)""",
    """CREATE TABLE records (
  id INTEGER PRIMARY KEY AUTOINCREMENT, memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
  source TEXT NOT NULL, trans TEXT NOT NULL, context TEXT NOT NULL DEFAULT '',
  created_by TEXT, modified_by TEXT, date_created TEXT, last_modified TEXT,
  reliability INTEGER NOT NULL DEFAULT 0, validated INTEGER NOT NULL DEFAULT 0,
  ref_count INTEGER NOT NULL DEFAULT 0)""",
    "CREATE INDEX records_memory ON records(memory_id)",
    "CREATE INDEX records_key ON records(memory_id, source)",
    """CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, role TEXT NOT NULL,
  password_hash TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '')""",
    "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE log (id INTEGER PRIMARY KEY, severity TEXT, at TEXT, message TEXT, user TEXT)",
)

_MEMORY_COLS = (
    "id", "name", "memtype", "creator", "created_on", "client", "source_language",
    "target_language", "notes", "modified_by", "modified_on",
)
_MEMORY_TEXT = ("name", "creator", "client", "source_language", "target_language", "notes", "modified_by")
_MEMORY_TIMES = ("created_on", "modified_on")

_RECORD_COLS = (
    "id", "memory_id", "source", "trans", "context", "created_by", "modified_by",
    "date_created", "last_modified", "reliability", "validated", "ref_count",
)
_RECORD_TEXT = ("source", "trans", "context", "created_by", "modified_by")
_RECORD_TIMES = ("date_created", "last_modified")

_USER_COLS = ("id", "name", "role", "password_hash", "ip")
_SELECT_MEMORY = f"SELECT {', '.join(_MEMORY_COLS)} FROM memories"
_SELECT_RECORD = f"SELECT {', '.join(_RECORD_COLS)} FROM records"
_SELECT_USER = f"SELECT {', '.join(_USER_COLS)} FROM users"

# Keep, per memory and source, the most recently modified record. Records without a time lose
# (NULL sorts last in DESC); equal times keep the highest (newest) id.
_COLLAPSE_ONE_TRANS = """
DELETE FROM records WHERE id IN (
  SELECT id FROM (
    SELECT id, ROW_NUMBER() OVER (
      PARTITION BY memory_id, source ORDER BY last_modified DESC, id DESC) AS rn
    FROM records)
  WHERE rn > 1)
"""

MatchEntry = tuple[int, str, str]

# One process-wide write lock (C2): it serialises this process's writers, so they queue here
# rather than on SQLite's busy timeout. The app opens one Store per data file; a Store's match
# cache doesn't see writes made through another Store on the same file (key checks do).
_WRITE_LOCK = threading.Lock()


class NotFound(LookupError):
    """The memory, record or user does not exist."""


class KeyConflict(Exception):
    """The record key (or user name) already belongs to another record (or user)."""


# ---------------------------------------------------------------------------- text encoding


def _enc(text):
    """TEXT for strings UTF-8 can hold; a BLOB of ``surrogatepass`` bytes for the rest."""
    if text is None or not isinstance(text, str) or text.isascii():
        return text
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-8", "surrogatepass")
    return text


def _dec(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "surrogatepass")
    return value


def _as_dict(item) -> dict:
    if is_dataclass(item):
        return asdict(item)
    return dict(item)


# ---------------------------------------------------------------------------- field checks


def _text(fields: Mapping[str, Any], name: str) -> str:
    value = fields.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text, not {type(value).__name__}")  # noqa: TRY004 - maps to 400
    return value


def _int(fields: Mapping[str, Any], name: str) -> int:
    value = fields[name]
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer: {value!r}") from exc


def _record_values(fields: Mapping[str, Any]) -> dict[str, Any]:
    """The record columns ``fields`` sets, checked and converted. Unknown keys are ignored."""
    values: dict[str, Any] = {}
    for name in _RECORD_TEXT:
        if name in fields:
            values[name] = _text(fields, name)
    for name in _RECORD_TIMES:
        if name in fields:
            values[name] = format_time(fields[name])
    if "reliability" in fields:
        reliability = _int(fields, "reliability")
        if not 0 <= reliability <= 9:
            raise ValueError(f"reliability must be 0-9: {reliability}")
        values["reliability"] = reliability
    if "validated" in fields:
        values["validated"] = 1 if parse_validated(fields["validated"]) else 0
    if "ref_count" in fields:
        values["ref_count"] = _int(fields, "ref_count")
    return values


def _memory_values(fields: Mapping[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name in _MEMORY_TEXT:
        if name in fields:
            values[name] = _text(fields, name)
    for name in _MEMORY_TIMES:
        if name in fields:
            values[name] = format_time(fields[name])
    if "memtype" in fields:
        if fields["memtype"] not in ("m", "g"):
            raise ValueError(f"memtype must be 'm' or 'g': {fields['memtype']!r}")
        values["memtype"] = fields["memtype"]
    if "name" in values and not values["name"]:
        raise ValueError("a memory needs a name")
    return values


def _check_key(source: str, trans: str) -> None:
    if not source or not trans:
        raise ValueError("a record needs a non-empty source and trans")


def _row_memory(row) -> Memory:
    d = {name: _dec(value) for name, value in zip(_MEMORY_COLS, row, strict=True)}
    for name in _MEMORY_TEXT:
        d[name] = d[name] or ""
    for name in _MEMORY_TIMES:
        d[name] = parse_time(d[name])
    return Memory(**d)


def _row_record(row) -> Record:
    d = {name: _dec(value) for name, value in zip(_RECORD_COLS, row, strict=True)}
    for name in ("created_by", "modified_by"):
        d[name] = d[name] or ""
    for name in _RECORD_TIMES:
        d[name] = parse_time(d[name])
    d["validated"] = bool(d["validated"])
    return Record(**d)


def _row_user(row) -> User:
    return User(*(_dec(value) for value in row))


def utf16_len(text: str) -> int:
    """The length Felix sees: UTF-16 code units (a supplementary-plane character is two)."""
    if text.isascii() or max(text) < "\U00010000":
        return len(text)
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _is_plain(text: str) -> bool:
    """True if every character is one UTF-16 code unit, so ``len`` is Felix's length."""
    return text.isascii() or max(text) < "\U00010000"


class _Bucket:
    """The cmp strings of one length, by record id, with a cached immutable snapshot."""

    __slots__ = ("items", "snap")

    def __init__(self):
        self.items: dict[int, str] = {}
        self.snap: tuple[tuple[int, ...], tuple[str, ...]] | None = None

    def snapshot(self) -> tuple[tuple[int, ...], tuple[str, ...]]:
        if self.snap is None:
            self.snap = (tuple(self.items), tuple(self.items.values()))
        return self.snap


class MatchBuckets:
    """One field's cmp strings grouped for the lookups' prefilters (an immutable snapshot).

    ``plain`` maps a length to ``(record ids, cmps)`` for the strings whose characters are all
    single UTF-16 units, so Python's ``len`` and character comparisons are Felix's. ``astral``
    holds ``(record id, cmp, UTF-16 length)`` for the rest. Ids within a group are in no
    particular order.
    """

    __slots__ = ("astral", "plain")

    def __init__(self, plain: dict[int, tuple[tuple[int, ...], tuple[str, ...]]], astral: tuple):
        self.plain = plain
        self.astral = astral


class _FieldIndex:
    """One field's cmp strings by length (``_Bucket``) plus the non-plain ones."""

    __slots__ = ("astral", "buckets")

    def __init__(self):
        self.buckets: dict[int, _Bucket] = {}
        self.astral: dict[int, str] = {}

    def add(self, record_id: int, cmp: str) -> None:
        if _is_plain(cmp):
            bucket = self.buckets.get(len(cmp))
            if bucket is None:
                bucket = self.buckets[len(cmp)] = _Bucket()
            bucket.items[record_id] = cmp
            bucket.snap = None
        else:
            self.astral[record_id] = cmp

    def remove(self, record_id: int, cmp: str) -> None:
        if _is_plain(cmp):
            bucket = self.buckets[len(cmp)]
            del bucket.items[record_id]
            bucket.snap = None
            if not bucket.items:
                del self.buckets[len(cmp)]
        else:
            del self.astral[record_id]

    def snapshot(self) -> MatchBuckets:
        plain = {length: bucket.snapshot() for length, bucket in self.buckets.items()}
        astral = tuple((rid, cmp, utf16_len(cmp)) for rid, cmp in self.astral.items())
        return MatchBuckets(plain, astral)


class _MatchCache:
    """A memory's match entries by id, plus each field's length index."""

    __slots__ = ("entries", "fields", "snapshot")

    def __init__(self):
        self.entries: dict[int, MatchEntry] = {}
        self.fields = (_FieldIndex(), _FieldIndex())  # source, trans
        self.snapshot: tuple[MatchEntry, ...] | None = None

    def put(self, entry: MatchEntry) -> None:
        record_id = entry[0]
        old = self.entries.get(record_id)
        if old == entry:
            return
        for index, field in enumerate(self.fields, start=1):
            if old is not None:
                field.remove(record_id, old[index])
            field.add(record_id, entry[index])
        self.entries[record_id] = entry
        self.snapshot = None

    def drop(self, record_id: int) -> None:
        old = self.entries.pop(record_id, None)
        if old is not None:
            for index, field in enumerate(self.fields, start=1):
                field.remove(record_id, old[index])
            self.snapshot = None


class _CacheBuild:
    """A cache being built, outside the cache lock. Writers committed meanwhile queue their
    cache updates in ``pending``; the builder applies them when it installs the cache."""

    __slots__ = ("cancelled", "done", "normalize", "pending")

    def __init__(self, normalize: Callable[[str], str]):
        self.normalize = normalize
        self.pending: list[tuple[str, Any]] = []  # ("put", Record) or ("drop", record id)
        self.cancelled = False
        self.done = threading.Event()


class Store:
    """The SQLite store. Create it with ``Store.open(path)``; see the module docstring."""

    def __init__(self, path: Path):
        self._path = Path(path)
        self._local = threading.local()
        self._lock = _WRITE_LOCK
        self._connections: list[sqlite3.Connection] = []
        self._connections_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._caches: dict[int, _MatchCache] = {}
        self._builds: dict[int, _CacheBuild] = {}
        self._normalize: Callable[[str], str] = prefs.DEFAULT_NORMALIZER

    # ------------------------------------------------------------------------ lifecycle

    @classmethod
    def open(cls, path: Path) -> "Store":
        """Open (and if needed create) the store at ``path``."""
        store = cls(path)
        try:
            store._init_schema()
            store._normalize = store._current_normalizer()
        except BaseException:
            store.close()
            raise
        return store

    def close(self) -> None:
        with self._connections_lock:
            connections, self._connections = self._connections, []
        for con in connections:
            con.close()
        with self._cache_lock:
            self._caches.clear()
            self._cancel_builds(list(self._builds))

    def _conn(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            # check_same_thread=False only so close() can close every thread's connection;
            # each connection is used by the thread that made it.
            con = sqlite3.connect(self._path, isolation_level=None, check_same_thread=False, timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=FULL")
            con.execute("PRAGMA foreign_keys=ON")
            with self._connections_lock:
                self._connections.append(con)
            self._local.con = con
        return con

    def connection_pragmas(self) -> dict[str, Any]:
        """journal_mode, synchronous and foreign_keys of the calling thread's connection."""
        con = self._conn()
        return {
            "journal_mode": con.execute("PRAGMA journal_mode").fetchone()[0],
            "synchronous": con.execute("PRAGMA synchronous").fetchone()[0],
            "foreign_keys": con.execute("PRAGMA foreign_keys").fetchone()[0],
        }

    def _init_schema(self) -> None:
        def create(con):
            exists = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
            ).fetchone()
            if exists:
                rows = con.execute("SELECT version FROM schema_version").fetchall()
                if rows != [(SCHEMA_VERSION,)]:
                    found = ", ".join(str(r[0]) for r in rows) or "none"
                    raise RuntimeError(
                        f"{self._path} has schema version {found}; this Memory Serves needs {SCHEMA_VERSION}"
                    )
                return None, None
            for statement in _SCHEMA:
                con.execute(statement)
            con.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
            return None, None

        self._write(create)

    def _write(self, work: Callable[[sqlite3.Connection], tuple[Any, Callable[[], None] | None]]):
        """Run ``work`` in one write transaction; after the commit, run its cache update."""
        with self._lock:
            con = self._conn()
            con.execute("BEGIN IMMEDIATE")
            try:
                result, after_commit = work(con)
                con.execute("COMMIT")
            except BaseException:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                raise
            if after_commit is not None:
                after_commit()
            return result

    # ------------------------------------------------------------------------ memories

    def list_memories(self) -> list[Memory]:
        rows = self._conn().execute(f"{_SELECT_MEMORY} ORDER BY id").fetchall()
        return [_row_memory(r) for r in rows]

    def get_memory(self, id: int) -> Memory | None:
        row = self._conn().execute(f"{_SELECT_MEMORY} WHERE id = ?", (id,)).fetchone()
        return _row_memory(row) if row else None

    def create_memory(self, fields: dict) -> Memory:
        values = _memory_values(fields)
        if "name" not in values:
            raise ValueError("a memory needs a name")
        if "memtype" not in values:
            raise ValueError("a memory needs a memtype ('m' or 'g')")
        now = format_time(utc_now())
        values.setdefault("created_on", now)
        values.setdefault("modified_on", now)
        for name in _MEMORY_TEXT:
            values.setdefault(name, "")

        def insert(con):
            cur = con.execute(
                f"INSERT INTO memories ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                [_enc(v) for v in values.values()],
            )
            return cur.lastrowid, None

        return self.get_memory(self._write(insert))

    def update_memory(self, id: int, fields: dict) -> Memory:
        values = _memory_values(fields)
        values.setdefault("modified_on", format_time(utc_now()))

        def update(con):
            if not con.execute("SELECT 1 FROM memories WHERE id = ?", (id,)).fetchone():
                raise NotFound(f"memory {id}")
            assignments = ", ".join(f"{name} = ?" for name in values)
            con.execute(f"UPDATE memories SET {assignments} WHERE id = ?", [*map(_enc, values.values()), id])
            return None, None

        self._write(update)
        return self.get_memory(id)

    def delete_memory(self, id: int) -> bool:
        def delete(con):
            deleted = con.execute("DELETE FROM memories WHERE id = ?", (id,)).rowcount > 0
            return deleted, lambda: self._cache_drop_memory(id)

        return self._write(delete)

    def memory_size(self, id: int) -> int:
        return self._conn().execute("SELECT COUNT(*) FROM records WHERE memory_id = ?", (id,)).fetchone()[0]

    # ------------------------------------------------------------------------ records

    def get_record(self, memory_id: int, record_id: int) -> Record | None:
        row = self._conn().execute(
            f"{_SELECT_RECORD} WHERE id = ? AND memory_id = ?", (record_id, memory_id)
        ).fetchone()
        return _row_record(row) if row else None

    def list_records(self, memory_id: int, offset: int, limit: int) -> list[Record]:
        rows = self._conn().execute(
            f"{_SELECT_RECORD} WHERE memory_id = ? ORDER BY id LIMIT ? OFFSET ?", (memory_id, limit, offset)
        ).fetchall()
        return [_row_record(r) for r in rows]

    def find_records(self, memory_id: int | None, predicate: Callable[[Record], bool], limit: int | None) -> list[Record]:
        """Records of ``memory_id`` (every memory if None), by id, for which ``predicate`` holds.

        Rows are streamed; the scan stops after ``limit`` matches (None: no limit).
        """
        if limit is not None and limit <= 0:
            return []
        if memory_id is None:
            cur = self._conn().execute(f"{_SELECT_RECORD} ORDER BY id")
        else:
            cur = self._conn().execute(f"{_SELECT_RECORD} WHERE memory_id = ? ORDER BY id", (memory_id,))
        found: list[Record] = []
        try:
            while rows := cur.fetchmany(500):
                for row in rows:
                    record = _row_record(row)
                    if predicate(record):
                        found.append(record)
                        if limit is not None and len(found) >= limit:
                            return found
        finally:
            cur.close()
        return found

    def _one_trans(self, con) -> bool:
        row = con.execute("SELECT value FROM settings WHERE key = 'one_trans_per_source'").fetchone()
        return bool(json.loads(row[0])) if row else prefs.DEFAULTS["one_trans_per_source"]

    def _key_owners(self, con, memory_id: int, source: str, trans: str) -> list[int]:
        """Ids in the memory with this key (``source`` alone in one-trans mode), lowest first."""
        if self._one_trans(con):
            rows = con.execute(
                "SELECT id FROM records WHERE memory_id = ? AND source = ? ORDER BY id", (memory_id, _enc(source))
            )
        else:
            rows = con.execute(
                "SELECT id FROM records WHERE memory_id = ? AND source = ? AND trans = ? ORDER BY id",
                (memory_id, _enc(source), _enc(trans)),
            )
        return [row[0] for row in rows]

    def _find_key(self, con, memory_id: int, source: str, trans: str) -> int | None:
        """The lowest id in the memory with this key."""
        owners = self._key_owners(con, memory_id, source, trans)
        return owners[0] if owners else None

    def _after_record_write(self, memory_id: int, old: Iterable[Record], new: Record | None):
        def after_commit():
            for record in old:
                if new is None or record.id != new.id:
                    self._cache_drop_record(memory_id, record.id)
            if new is not None:
                self._cache_put(new)

        return after_commit

    def _read_record(self, con, memory_id: int, record_id: int) -> Record | None:
        row = con.execute(f"{_SELECT_RECORD} WHERE id = ? AND memory_id = ?", (record_id, memory_id)).fetchone()
        return _row_record(row) if row else None

    def _set_record(self, con, record_id: int, values: dict[str, Any]) -> None:
        assignments = ", ".join(f"{name} = ?" for name in values)
        con.execute(f"UPDATE records SET {assignments} WHERE id = ?", [*map(_enc, values.values()), record_id])

    def upsert_record(
        self, memory_id: int, fields: dict, *, allow_update: bool = True, new_defaults: Mapping | None = None
    ) -> tuple[Record, bool]:
        """Add a record, or update the one with the same key. Returns ``(record, created)``.

        Extra to C2 (step 07): with ``allow_update=False`` an existing key raises
        ``KeyConflict`` and nothing changes (checked in the write transaction).
        ``new_defaults`` are fields used only when a new record is created and ``fields``
        doesn't set them (the API's ``created_by``).
        """
        values = _record_values(fields)
        source, trans = values.get("source", ""), values.get("trans", "")
        _check_key(source, trans)
        defaults = _record_values(new_defaults or {})

        def upsert(con):
            if not con.execute("SELECT 1 FROM memories WHERE id = ?", (memory_id,)).fetchone():
                raise NotFound(f"memory {memory_id}")
            existing = self._find_key(con, memory_id, source, trans)
            if existing is not None and not allow_update:
                raise KeyConflict(f"record {existing} already has that key")
            if existing is None:
                for name, value in defaults.items():
                    values.setdefault(name, value)
            if existing is not None:
                values.setdefault("last_modified", format_time(utc_now()))
                self._set_record(con, existing, values)
                record_id, created = existing, False
            else:
                now = format_time(utc_now())
                values.setdefault("date_created", now)
                values.setdefault("last_modified", now)
                values.setdefault("created_by", "")
                values.setdefault("modified_by", "")
                cur = con.execute(
                    f"INSERT INTO records (memory_id, {', '.join(values)}) VALUES (?, {', '.join('?' * len(values))})",
                    [memory_id, *map(_enc, values.values())],
                )
                record_id, created = cur.lastrowid, True
            record = self._read_record(con, memory_id, record_id)
            return (record, created), self._after_record_write(memory_id, (), record)

        return self._write(upsert)

    def update_record(self, memory_id: int, record_id: int, fields: dict) -> Record:
        """Change a record. ``NotFound`` if missing; ``KeyConflict`` if its new key is taken."""
        return self._update_record(memory_id, record_id, fields, replace_duplicates=False)[0]

    def update_record_replacing(self, memory_id: int, record_id: int, fields: dict) -> tuple[Record, bool]:
        """Like ``update_record``, but records that already have the new key are deleted in the
        same transaction. Returns ``(record, True if any were deleted)``. Extra to C2, for
        search and replace."""
        return self._update_record(memory_id, record_id, fields, replace_duplicates=True)

    def _update_record(
        self, memory_id: int, record_id: int, fields: dict, *, replace_duplicates: bool
    ) -> tuple[Record, bool]:
        values = _record_values(fields)

        def update(con):
            current = self._read_record(con, memory_id, record_id)
            if current is None:
                raise NotFound(f"record {record_id} in memory {memory_id}")
            source = values.get("source", current.source)
            trans = values.get("trans", current.trans)
            _check_key(source, trans)
            owners = [i for i in self._key_owners(con, memory_id, source, trans) if i != record_id]
            if owners and not replace_duplicates:
                raise KeyConflict(f"record {owners[0]} already has that key")
            dropped = [current]
            for owner in owners:
                dropped.append(self._read_record(con, memory_id, owner))
                con.execute("DELETE FROM records WHERE id = ?", (owner,))
            values.setdefault("last_modified", format_time(utc_now()))
            self._set_record(con, record_id, values)
            record = self._read_record(con, memory_id, record_id)
            return (record, bool(owners)), self._after_record_write(memory_id, dropped, record)

        return self._write(update)

    def delete_record(self, memory_id: int, record_id: int) -> bool:
        def delete(con):
            old = self._read_record(con, memory_id, record_id)
            if old is None:
                return False, None
            con.execute("DELETE FROM records WHERE id = ?", (record_id,))
            return True, self._after_record_write(memory_id, (old,), None)

        return self._write(delete)

    # ------------------------------------------------------------------------ match cache

    def match_entries(self, memory_id: int) -> Sequence[MatchEntry]:
        """``(record_id, source_cmp, trans_cmp)`` for every record of the memory, by id.

        The result is an immutable snapshot; later writes don't change it.
        """
        while True:
            with self._cache_lock:
                cache = self._caches.get(memory_id)
                if cache is not None:
                    if cache.snapshot is None:
                        cache.snapshot = tuple(cache.entries.values())
                    return cache.snapshot
            self._build_cache(memory_id)

    def match_buckets(self, memory_id: int, field: str) -> MatchBuckets:
        """The memory's ``source`` or ``trans`` cmp strings grouped by length (an immutable
        snapshot), for the lookups' length prefilters. Extra to C2. ``NotFound`` for an
        unknown memory."""
        index = ("source", "trans").index(field)
        while True:
            with self._cache_lock:
                cache = self._caches.get(memory_id)
                if cache is not None:
                    return cache.fields[index].snapshot()
            self._build_cache(memory_id)

    def normalize(self, text: str) -> str:
        """``text`` normalized as the match cache normalizes records (current settings)."""
        return self._normalize(text)

    def _build_cache(self, memory_id: int) -> None:
        """Build the memory's cache, or wait for the build another thread has started.

        The records are read and normalized without the cache lock, so writers (which update
        caches after their commit) and readers of other memories don't wait. A writer that
        commits during the build queues its update on the build. The build registers before
        its SELECT, so every write is either in the SELECT or queued (or both: updates are
        idempotent and queued in commit order). A build cancelled meanwhile (memory deleted,
        normalization changed) is discarded; the caller tries again.
        """
        with self._cache_lock:
            if memory_id in self._caches:
                return
            build = self._builds.get(memory_id)
            owner = build is None
            if owner:
                build = self._builds[memory_id] = _CacheBuild(self._normalize)
        if not owner:
            build.done.wait()
            return
        try:
            con = self._conn()
            if not con.execute("SELECT 1 FROM memories WHERE id = ?", (memory_id,)).fetchone():
                raise NotFound(f"memory {memory_id}")
            norm = build.normalize
            cache = _MatchCache()
            for record_id, source, trans in con.execute(
                "SELECT id, source, trans FROM records WHERE memory_id = ? ORDER BY id", (memory_id,)
            ):
                cache.put((record_id, norm(_dec(source)), norm(_dec(trans))))
            with self._cache_lock:
                if not build.cancelled:
                    for action, item in build.pending:
                        if action == "put":
                            cache.put((item.id, norm(item.source), norm(item.trans)))
                        else:
                            cache.drop(item)
                    self._caches[memory_id] = cache
        finally:
            with self._cache_lock:
                if self._builds.get(memory_id) is build:
                    del self._builds[memory_id]
            build.done.set()

    def _forget_records(self) -> None:
        """After a write that changed many records or the normalization: drop the match caches
        (called under the write lock)."""
        self.rebuild_match_cache()

    def rebuild_match_cache(self) -> None:
        """Drop every memory's cache and reread the normalization settings.

        Each cache is rebuilt, with the current settings, the next time it is used.
        """
        normalize = self._current_normalizer()
        with self._cache_lock:
            self._normalize = normalize
            self._caches.clear()
            self._cancel_builds(list(self._builds))

    def _cancel_builds(self, memory_ids) -> None:
        """Discard the builds in progress for ``memory_ids`` (called with the cache lock)."""
        for memory_id in memory_ids:
            build = self._builds.pop(memory_id, None)
            if build is not None:
                build.cancelled = True

    def _cache_put(self, record: Record) -> None:
        norm = self._normalize
        entry = (record.id, norm(record.source), norm(record.trans))  # outside the lock
        with self._cache_lock:
            cache = self._caches.get(record.memory_id)
            if cache is not None:
                if self._normalize is not norm:  # the settings changed meanwhile (rare)
                    entry = (record.id, self._normalize(record.source), self._normalize(record.trans))
                cache.put(entry)
            elif (build := self._builds.get(record.memory_id)) is not None:
                build.pending.append(("put", record))

    def _cache_drop_record(self, memory_id: int, record_id: int) -> None:
        with self._cache_lock:
            cache = self._caches.get(memory_id)
            if cache is not None:
                cache.drop(record_id)
            elif (build := self._builds.get(memory_id)) is not None:
                build.pending.append(("drop", record_id))

    def _cache_drop_memory(self, memory_id: int) -> None:
        with self._cache_lock:
            self._caches.pop(memory_id, None)
            self._cancel_builds([memory_id])

    def _current_normalizer(self) -> Callable[[str], str]:
        return prefs.make_normalizer({key: self.get_setting(key) for key in prefs.NORMALIZE_KEYS})

    # ------------------------------------------------------------------------ users

    def list_users(self) -> list[User]:
        return [_row_user(r) for r in self._conn().execute(f"{_SELECT_USER} ORDER BY id")]

    def get_user(self, id: int) -> User | None:
        row = self._conn().execute(f"{_SELECT_USER} WHERE id = ?", (id,)).fetchone()
        return _row_user(row) if row else None

    def get_user_by_name(self, name: str) -> User | None:
        row = self._conn().execute(f"{_SELECT_USER} WHERE name = ?", (_enc(name),)).fetchone()
        return _row_user(row) if row else None

    @staticmethod
    def _user_values(fields: Mapping[str, Any]) -> dict[str, Any]:
        values = {name: _text(fields, name) for name in ("name", "role", "password_hash", "ip") if name in fields}
        if "name" in values and not values["name"]:
            raise ValueError("a user needs a name")
        if "role" in values and values["role"] not in ROLES:
            raise ValueError(f"role must be one of {ROLES}: {values['role']!r}")
        return values

    def create_user(self, name: str, role: str, password_hash: str, ip: str = "") -> User:
        """Add a user. ``KeyConflict`` if the name is taken; ``ValueError`` for a bad role."""
        values = self._user_values({"name": name, "role": role, "password_hash": password_hash, "ip": ip})

        def insert(con):
            try:
                cur = con.execute(
                    "INSERT INTO users (name, role, password_hash, ip) VALUES (?, ?, ?, ?)",
                    [_enc(v) for v in values.values()],
                )
            except sqlite3.IntegrityError as exc:
                raise KeyConflict(f"user {name!r} already exists") from exc
            return cur.lastrowid, None

        return self.get_user(self._write(insert))

    def create_first_user(self, name: str, role: str, password_hash: str, ip: str = "") -> User:
        """``create_user``, but only while there are no users: the check and the insert are one
        write transaction, so two first-run submits can't both create an admin. ``KeyConflict``
        if a user exists."""
        values = self._user_values({"name": name, "role": role, "password_hash": password_hash, "ip": ip})

        def insert(con):
            if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise KeyConflict("there is already a user")
            cur = con.execute(
                "INSERT INTO users (name, role, password_hash, ip) VALUES (?, ?, ?, ?)",
                [_enc(v) for v in values.values()],
            )
            return cur.lastrowid, None

        return self.get_user(self._write(insert))

    def update_user(self, id: int, fields: dict) -> User:
        values = self._user_values(fields)

        def update(con):
            if not con.execute("SELECT 1 FROM users WHERE id = ?", (id,)).fetchone():
                raise NotFound(f"user {id}")
            if values:
                assignments = ", ".join(f"{name} = ?" for name in values)
                try:
                    con.execute(f"UPDATE users SET {assignments} WHERE id = ?", [*map(_enc, values.values()), id])
                except sqlite3.IntegrityError as exc:
                    raise KeyConflict(f"user {values.get('name')!r} already exists") from exc
            return None, None

        self._write(update)
        return self.get_user(id)

    def delete_user(self, id: int) -> bool:
        return self._write(lambda con: (con.execute("DELETE FROM users WHERE id = ?", (id,)).rowcount > 0, None))

    # ------------------------------------------------------------------------ settings

    def get_setting(self, key: str, default=None):
        """The stored value; else ``default``; else the built-in default (``settings.DEFAULTS``)."""
        row = self._conn().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return json.loads(row[0])
        return default if default is not None else prefs.DEFAULTS.get(key)

    def set_setting(self, key: str, value) -> None:
        """Store a JSON-serialisable value (``TypeError`` otherwise).

        ``normalize_*`` rebuilds the match cache. Turning ``one_trans_per_source`` on keeps only
        the most recently modified record per source in each memory, in the same transaction.
        """
        text = json.dumps(value)
        collapse = key == "one_trans_per_source" and bool(value)

        rebuild = collapse or key in prefs.NORMALIZE_KEYS

        def write(con):
            con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, text))
            if collapse:
                con.execute(_COLLAPSE_ONE_TRANS)
            return None, (self._forget_records if rebuild else None)

        self._write(write)

    # ------------------------------------------------------------------------ log

    def add_log(self, severity: str, message: str, user: str = "") -> None:
        at = format_time(utc_now())
        self._write(
            lambda con: (
                con.execute(
                    "INSERT INTO log (severity, at, message, user) VALUES (?, ?, ?, ?)",
                    (_enc(severity), at, _enc(message), _enc(user or "")),
                ),
                None,
            )
        )

    def clear_log(self) -> None:
        """Delete every log entry. Extra to C2, for the web UI's "Clear Log"."""
        self._write(lambda con: (con.execute("DELETE FROM log"), None))

    def list_log(self, limit: int = 200) -> list[LogEntry]:
        """The newest ``limit`` entries, newest first."""
        rows = self._conn().execute(
            "SELECT id, severity, at, message, user FROM log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            LogEntry(id=r[0], severity=_dec(r[1]) or "", at=parse_time(r[2]), message=_dec(r[3]) or "", user=_dec(r[4]) or "")
            for r in rows
        ]

    # ------------------------------------------------------------------------ bulk load

    def bulk_load(self, memories: Iterable, records: Iterable, users: Iterable, settings: dict, log: Iterable,
                  *, last_record_id: int = 0) -> None:
        """Load a whole data set into an empty store in one transaction, keeping every id.

        Items are C2 dataclasses or dicts with their fields. Record keys must be unique under
        the loaded ``one_trans_per_source`` setting (``KeyConflict`` otherwise). The records,
        memories and users AUTOINCREMENT sequences end at the highest loaded ids, so new ones
        get higher ids; the records sequence ends at ``last_record_id`` instead if that is higher.
        """
        memories = [_as_dict(m) for m in memories]
        records = [_as_dict(r) for r in records]
        users = [_as_dict(u) for u in users]
        log = [_as_dict(e) for e in log]
        settings_rows = [(key, json.dumps(value)) for key, value in settings.items()]
        one_trans = bool(settings.get("one_trans_per_source", prefs.DEFAULTS["one_trans_per_source"]))

        def load(con):
            for table in ("memories", "records", "users", "settings", "log"):
                if con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise RuntimeError(f"bulk_load needs an empty store; table {table} has rows")
            for m in memories:
                values = _memory_values(m)
                if "name" not in values or "memtype" not in values:
                    raise ValueError(f"memory {m.get('id')} needs a name and a memtype")
                values["id"] = int(m["id"])
                con.execute(
                    f"INSERT INTO memories ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                    [_enc(v) for v in values.values()],
                )
            keys = set()
            for r in records:
                values = _record_values(r)
                _check_key(values.get("source", ""), values.get("trans", ""))
                memory_id = int(r["memory_id"])
                key = (memory_id, values["source"]) if one_trans else (memory_id, values["source"], values["trans"])
                if key in keys:
                    raise KeyConflict(f"record {r.get('id')}: duplicate key in memory {memory_id}")
                keys.add(key)
                values.setdefault("context", "")
                values["id"] = int(r["id"])
                values["memory_id"] = memory_id
                con.execute(
                    f"INSERT INTO records ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                    [_enc(v) for v in values.values()],
                )
            for u in users:
                values = self._user_values(u)
                values["id"] = int(u["id"])
                values.setdefault("ip", "")
                con.execute(
                    f"INSERT INTO users ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                    [_enc(v) for v in values.values()],
                )
            con.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", settings_rows)
            for e in log:
                con.execute(
                    "INSERT INTO log (id, severity, at, message, user) VALUES (?, ?, ?, ?, ?)",
                    (int(e["id"]), _enc(e.get("severity") or ""), format_time(e.get("at")),
                     _enc(e.get("message") or ""), _enc(e.get("user") or "")),
                )
            if last_record_id > max((int(r["id"]) for r in records), default=0) and not con.execute(
                "UPDATE sqlite_sequence SET seq = ? WHERE name = 'records'", (last_record_id,)
            ).rowcount:
                con.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('records', ?)", (last_record_id,))
            return None, self._forget_records

        self._write(load)
