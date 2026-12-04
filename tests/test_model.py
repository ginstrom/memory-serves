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


# ---------------------------------------------------------------------------- dates at the edges (step 07 review r2)

EDGE_TEXTS = ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"]


@pytest.mark.parametrize("text", EDGE_TEXTS)
def test_parse_time_outside_years_1_to_9999_in_utc_is_a_value_error(text):
    with pytest.raises(ValueError, match="out of range"):
        model.parse_time(text)


def test_to_utc_outside_years_1_to_9999_is_a_value_error():
    with pytest.raises(ValueError, match="out of range"):
        model.to_utc(datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))))
    assert model.parse_time("0001-01-01T00:00:00Z").year == 1
    assert model.parse_time("9999-12-31T23:59:59Z").year == 9999


@pytest.mark.parametrize("text", ["0001/01/01 00:00:00", "9999/12/31 23:59:59", "0001/01/01", "1969/07/20 20:17:40"])
def test_a_felix_file_time_at_the_edges_never_raises(text):
    # Local time near year 1 or 9999 can fall outside the range in UTC, and Windows cannot give
    # the local zone before 1970; the time is kept (as UTC at worst), not an error or lost.
    from memoryserves.web.mem_parser import parse_felix_time

    result = parse_felix_time(text)
    assert result is not None and result.utcoffset() == timedelta(0)
    assert abs(result.replace(tzinfo=None) - datetime.fromisoformat(text.replace("/", "-"))) <= timedelta(days=1)


@pytest.mark.parametrize(
    "when",
    [datetime(1, 1, 1, tzinfo=UTC), datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC), datetime(1969, 7, 20, tzinfo=UTC)],
)
def test_a_download_time_at_the_edges_never_raises(when):
    from memoryserves.web.downloads import to_date

    assert len(to_date(when)) == len("2026/11/30 08:00:00")
