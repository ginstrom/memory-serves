"""
Unit tests for dataloader module, ported to ``memoryserves.legacy_import`` (step 06).

The 2.x save loop (TestSave) is gone: the store commits every write (step 03). The repair
helpers for 2.x pickled data live on in the importer. One behaviour changed on purpose: 2.x
logged a memory it couldn't read and carried on without it; the import now fails as a whole
(import-failed mode), so no memory is silently left behind.
"""

import datetime

import pytest

from memoryserves import legacy_import
from tests.py2pickle import dumps2


def _local(*args):
    return datetime.datetime(*args).astimezone(datetime.UTC).replace(microsecond=0)


class TestMassageDates:
    """
    Unit tests for massage_dates function
    """

    def test_created_tuple(self):
        """
        If the date_created is a tuple, it is converted to a datetime.
        """
        rec = legacy_import.record_from_2x({"source": "s", "trans": "t", "date_created": (2010, 10, 9, 8, 7, 6)}, 1)
        assert rec.date_created == _local(2010, 10, 9, 8, 7, 6)

    def test_modified_tuple(self):
        """
        If the last_modified is a tuple, it is converted to a datetime.
        """
        rec = legacy_import.record_from_2x({"source": "s", "trans": "t", "last_modified": (2010, 10, 9, 8, 7, 6)}, 1)
        assert rec.last_modified == _local(2010, 10, 9, 8, 7, 6)


class TestMassageMemories:
    """
    Unit tests for `massage_memories` class.
    """

    def test_exception(self, tmp_path):
        """
        A memory whose records can't be read fails the import (2.x logged it and went on).
        """
        (tmp_path / "data.pk").write_bytes(dumps2({b"memories": {1: {b"records": {1: 42}, b"name": "foo", b"id": 1}}}))
        with pytest.raises(legacy_import.LegacyImportError, match="memory 1"):
            legacy_import.run(tmp_path, tmp_path / "memoryserves.db")


class TestMassageRecords:
    """
    Unit tests for `massage_records` function
    """

    def test_str_id(self):
        """
        A record's non-int memory_id is ignored: it belongs to the memory that holds it.
        """
        data = legacy_import.parse_pickled(
            {"memories": {7: {"name": "m", "records": {1: {"memory_id": "foo", "source": "s", "trans": "t"}}}}}
        )
        mem = data.memories[0]
        assert legacy_import.record_from_2x(mem["records"][0], mem["id"]).memory_id == 7
