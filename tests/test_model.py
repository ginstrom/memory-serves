"""memoryserves.model: the C2 dataclasses and the time helpers."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from memoryserves import model


def test_format_time_is_iso_8601_utc_with_z():
    when = datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)
    assert model.format_time(when) == "2026-11-30T08:00:00Z"


def test_format_time_converts_other_zones_to_utc():
    jst = timezone(timedelta(hours=9))
    when = datetime(2026, 11, 30, 17, 0, 0, tzinfo=jst)
    assert model.format_time(when) == "2026-11-30T08:00:00Z"


def test_format_time_none_is_none():
    assert model.format_time(None) is None


def test_format_time_rejects_naive():
    with pytest.raises(ValueError):
        model.format_time(datetime(2026, 11, 30, 8, 0, 0))


def test_parse_time_round_trips_as_aware_utc():
    when = model.parse_time("2026-11-30T08:00:00Z")
    assert when == datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)
    assert when.utcoffset() == timedelta(0)
    assert model.format_time(when) == "2026-11-30T08:00:00Z"


def test_parse_time_accepts_an_offset_and_converts_to_utc():
    when = model.parse_time("2026-11-30T17:00:00+09:00")
    assert when == datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)
    assert when.tzinfo == UTC


@pytest.mark.parametrize("empty", [None, ""])
def test_parse_time_empty_is_none(empty):
    assert model.parse_time(empty) is None


def test_parse_time_rejects_naive_text():
    with pytest.raises(ValueError):
        model.parse_time("2026-11-30T08:00:00")


def test_parse_time_rejects_garbage():
    with pytest.raises(ValueError):
        model.parse_time("??:00:00 00:00:00")


def test_to_utc_accepts_aware_datetime_text_and_none():
    jst = timezone(timedelta(hours=9))
    assert model.to_utc(datetime(2026, 1, 1, 9, tzinfo=jst)) == datetime(2026, 1, 1, tzinfo=UTC)
    assert model.to_utc("2026-01-01T00:00:00Z") == datetime(2026, 1, 1, tzinfo=UTC)
    assert model.to_utc(None) is None


def test_to_utc_rejects_naive_datetime():
    with pytest.raises(ValueError):
        model.to_utc(datetime(2026, 1, 1))


def test_utc_now_is_aware_utc_whole_seconds():
    now = model.utc_now()
    assert now.tzinfo == UTC
    assert now.microsecond == 0


def test_dataclass_fields_follow_c2():
    names = {
        model.Memory: [
            "id", "name", "memtype", "creator", "created_on", "client", "source_language",
            "target_language", "notes", "modified_by", "modified_on",
        ],
        model.Record: [
            "id", "memory_id", "source", "trans", "context", "created_by", "modified_by",
            "date_created", "last_modified", "reliability", "validated", "ref_count",
        ],
        model.User: ["id", "name", "role", "password_hash", "ip"],
        model.LogEntry: ["id", "severity", "at", "message", "user"],
    }
    for cls, expected in names.items():
        assert list(cls.__dataclass_fields__) == expected, cls.__name__
