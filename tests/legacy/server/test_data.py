#!/usr/bin/env python

import unittest
from memoryserves_2x import data
import win32api
import importlib
import pytest

pytestmark = pytest.mark.legacy_port

class TestData(unittest.TestCase):
    def test_user_name(self):
        assert data.USER_NAME == "Ryan", data.USER_NAME

    def test_bad_username(self):
        def raise_func():
            raise Exception("foo")
        old_get = data.win32api.GetUserName
        data.win32api.GetUserName = raise_func
        importlib.reload(data)
        assert data.USER_NAME == "Default", data.USER_NAME
        data.win32api.GetUserName = old_get
        importlib.reload(data)
