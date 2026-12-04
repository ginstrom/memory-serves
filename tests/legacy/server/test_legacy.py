#encoding: UTF8
"""
2.x ``legacy`` module tests (the SQLAlchemy ``data.db`` layer), ported in step 06.

2.x read ``data.db`` through SQLAlchemy; 3.0 only imports it, with ``legacy_import``. Times are
converted from naive server-local time to UTC, and an unreadable time is left empty where 2.x
used the current time. ``parse_validated`` is ``memoryserves.model.parse_validated``.
"""

import datetime
import shutil
import unittest
from pathlib import Path

from memoryserves import legacy_import, model

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "legacy"


def _local(*args):
    return datetime.datetime(*args).astimezone(datetime.UTC).replace(microsecond=0)


class TestParseTime(unittest.TestCase):
    def test_datetime(self):
        """
        A datetime object is kept (as UTC)
        """
        expr = datetime.datetime(1999, 9, 9, 9, 9, 9)
        actual = legacy_import.legacy_time(expr)
        expected = _local(1999, 9, 9, 9, 9, 9)
        assert actual == expected, actual

    def test_unicode(self):
        """
        A unicode string is parsed into a datetime object.
        """
        expr = "1998/1/1 5:6:7"
        actual = legacy_import.legacy_time(expr)
        expected = _local(1998, 1, 1, 5, 6, 7)
        assert actual == expected, actual

    def test_bogus(self):
        """
        A bogus string is no time (2.x used the current time)
        """
        expr = "foo"
        actual = legacy_import.legacy_time(expr)
        assert actual is None


class TestParseValidated(unittest.TestCase):
    def test_true(self):
        validated = "true"
        actual = model.parse_validated(validated)
        assert actual is True, actual

    def test_True(self):
        validated = "True"
        actual = model.parse_validated(validated)
        assert actual is True, actual

    def test_false(self):
        validated = "false"
        actual = model.parse_validated(validated)
        assert actual is False, actual

    def test_False(self):
        validated = "False"
        actual = model.parse_validated(validated)
        assert actual is False, actual

    def test_FalseActual(self):
        validated = False
        actual = model.parse_validated(validated)
        assert actual is False, actual

    def test_TrueActual(self):
        validated = True
        actual = model.parse_validated(validated)
        assert actual is True, actual

    def test_foo(self):
        validated = "foo"
        actual = model.parse_validated(validated)
        assert actual is True, actual


def test_load_memories(tmp_path):
    """
    Load memories (with their records) from the database: the archive's testdata.db holds one
    memory, "foo", with id 1.
    """
    shutil.copy(FIXTURES / "v2-testdata-db" / "data.db", tmp_path / "data.db")
    data = legacy_import.read_sqlite(tmp_path / "data.db")
    assert [(m["id"], m["name"], m["records"]) for m in data.memories] == [(1, "foo", [])]
    mem = legacy_import.memory_from_2x(data.memories[0])
    assert (mem.id, mem.name, mem.memtype) == (1, "foo", "m")
