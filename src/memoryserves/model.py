"""Data classes (contract C2) and the pure helpers ported from 2.1.3's ``model.py``.

Times are timezone-aware UTC ``datetime`` values or ``None``. The store keeps them as ISO 8601
UTC text with whole seconds (``2026-11-30T08:00:00Z``); ``format_time`` and ``parse_time``
convert between the two. A naive ``datetime`` is an error, because its zone is unknown.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

MemType = Literal["m", "g"]
Role = Literal["admin", "user", "guest", "anon"]
ROLES = ("admin", "user", "guest", "anon")


@dataclass
class Memory:
    id: int
    name: str
    memtype: MemType
    creator: str = ""
    created_on: datetime | None = None
    client: str = ""
    source_language: str = ""
    target_language: str = ""
    notes: str = ""
    modified_by: str = ""
    modified_on: datetime | None = None


@dataclass
class Record:
    id: int
    memory_id: int
    source: str
    trans: str
    context: str = ""
    created_by: str = ""
    modified_by: str = ""
    date_created: datetime | None = None
    last_modified: datetime | None = None
    reliability: int = 0
    validated: bool = False
    ref_count: int = 0


@dataclass
class User:
    id: int
    name: str
    role: Role
    password_hash: str
    ip: str = ""


@dataclass
class LogEntry:
    id: int
    severity: str
    at: datetime | None
    message: str
    user: str = ""


# ---------------------------------------------------------------------------- times


def utc_now() -> datetime:
    """The current time as aware UTC, to the whole second (the stored precision)."""
    return datetime.now(UTC).replace(microsecond=0)


def to_utc(value: datetime | str | None) -> datetime | None:
    """An aware UTC ``datetime`` from an aware ``datetime``, ISO 8601 text or ``None``."""
    if value is None:
        return None
    if isinstance(value, str):
        return parse_time(value)
    if not isinstance(value, datetime):
        raise ValueError(f"not a time: {value!r}")  # noqa: TRY004 - callers map ValueError to 400
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"naive datetime (no time zone): {value!r}")
    return _in_utc(value)


def _in_utc(value: datetime) -> datetime:
    """``value`` in UTC; ValueError (not OverflowError) if that falls outside years 1-9999."""
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError(f"time out of range in UTC (years 1-9999): {value.isoformat()}") from exc


def format_time(value: datetime | None) -> str | None:
    """ISO 8601 UTC text with a ``Z`` and whole seconds, or ``None``."""
    when = to_utc(value)
    if when is None:
        return None
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: str | None) -> datetime | None:
    """Parse ISO 8601 text with a zone (``Z`` or an offset) into aware UTC; empty is ``None``."""
    if not text:
        return None
    try:
        when = datetime.fromisoformat(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"not an ISO 8601 time: {text!r}") from exc
    if when.tzinfo is None:
        raise ValueError(f"ISO 8601 time without a zone: {text!r}")
    return _in_utc(when)


# ---------------------------------------------------------------------------- record keys


def is_key_valid(key) -> bool:
    """2.x ``is_key_valid``: a key, and every part of a tuple key, must be non-empty."""
    if not key:
        return False
    if isinstance(key, str):
        return True
    return all(part for part in key)


def _field(record: Record | Mapping[str, Any], name: str) -> str:
    if isinstance(record, Mapping):
        return record.get(name) or ""
    return getattr(record, name)


def make_key_both(record: Record | Mapping[str, Any]) -> tuple[str, str]:
    """The record key ``(source, trans)``."""
    return (_field(record, "source"), _field(record, "trans"))


def make_key_source(record: Record | Mapping[str, Any]) -> str:
    """The record key when the setting ``one_trans_per_source`` is on: ``source`` alone."""
    return _field(record, "source")


# ---------------------------------------------------------------------------- values and stats


def parse_validated(validated) -> bool:
    """2.x ``parse_validated``: ``"true"``/``"True"``/``"false"``/``"False"`` or truthiness."""
    lookup = {"true": True, "True": True, "false": False, "False": False}
    if isinstance(validated, str) and validated in lookup:
        return lookup[validated]
    return bool(validated)


def percent_validated(records: Iterable[Record]) -> float:
    """The fraction (0.0-1.0) of ``records`` that are validated; 0 when there are none."""
    records = list(records)
    if not records:
        return 0
    return sum(1 for r in records if r.validated) / len(records)


def reliability_stats(records: Iterable[Record]) -> tuple[int, int, float]:
    """2.x ``reliability_stats``: ``(low, high, average)`` reliability, ``(0, 0, 0.0)`` if empty."""
    records = list(records)
    high, low, total = 0, 9, 0
    for record in records:
        high = max(high, record.reliability)
        total += record.reliability
        low = min(low, record.reliability)
    low = min(high, low)
    high = max(high, low)
    ave = total / len(records) if records else 0.0
    return low, high, ave
