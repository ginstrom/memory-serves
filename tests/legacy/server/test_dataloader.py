"""
Unit tests for dataloader module

The 2.x save loop (TestSave) is gone: the store commits every write (step 03). The repair
helpers for 2.x pickled data are kept for step 06 (legacy import).
"""

import unittest
import datetime

from unittest import mock

from memoryserves_2x import dataloader
import pytest

pytestmark = pytest.mark.legacy_port


class TestMassageDates(unittest.TestCase):
    """
    Unit tests for massage_dates function
    """

    def test_created_tuple(self):
        """
        If the date_created is a tuple, it is converted to a datetime.
        """
        record = mock.Mock()
        record.date_created = (2010, 10, 9, 8, 7, 6)
        expected = datetime.datetime(2010, 10, 9, 8, 7, 6)
        actual = dataloader.massage_dates(record).date_created

        assert actual == expected, actual

    def test_modified_tuple(self):
        """
        If the last_modified is a tuple, it is converted to a datetime.
        """
        record = mock.Mock()
        record.last_modified = (2010, 10, 9, 8, 7, 6)
        expected = datetime.datetime(2010, 10, 9, 8, 7, 6)
        actual = dataloader.massage_dates(record).last_modified

        assert actual == expected, actual

class TestMassageMemories(unittest.TestCase):
    """
    Unit tests for `massage_memories` class.
    """
    def test_exception(self):
        """
        The function handles exceptions correctly.
        """
        with mock.patch("memoryserves_2x.dataloader.massage_records") as mock_mr:
            with mock.patch("memoryserves_2x.dataloader.logger") as mock_log:
                mock_mr.side_effect = Exception("boom")
                memory = mock.Mock()
                memory.mem = {'records': [], 'name': "foo", "id": 1}
                dataloader.massage_memories({1: memory})
                mock_log.exception.assert_called_once_with(" ... Failed to parse memory")


class TestMassageRecords(unittest.TestCase):
    """
    Unit tests for `massage_records` function
    """

    def test_str_id(self):
        """
        If a record has a non-int id value, it is deleted.
        """

        actual = {"memory_id": "foo", "source": "s", "trans": "t"}
        records = {1: actual}
        expected = {"source": "s", "trans": "t"}
        list(dataloader.massage_records(records))
        assert actual == expected, actual
