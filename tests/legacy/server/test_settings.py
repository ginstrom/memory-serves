#coding: UTF8
"""
2.x settings tests. Step 03 ports the normalizer, the preference defaults and storing
preferences (now ``Store`` settings instead of a pickled prefs file). The CherryPy configuration,
host and command line are step 05's, and those tests stay marked ``legacy_port``.
"""

import unittest
import socket

from unittest import mock

from memoryserves_2x import loc
from memoryserves_2x import settings as settings_2x
from memoryserves import settings
import pytest


class TestNormalizer(unittest.TestCase):
    def test_plain(self):
        normalizer = settings.make_normalizer({})
        val = normalizer("SPAM")
        assert val == "SPAM", val

    def test_plain_html(self):
        normalizer = settings.make_normalizer({})
        val = normalizer("<strong>SPAM</strong>")
        assert val == "SPAM", val

    def test_case(self):
        normalizer = settings.make_normalizer(dict(normalize_case=True))
        val = normalizer("SPAM")
        assert val == "spam", val

    def test_width_numbers(self):
        normalizer = settings.make_normalizer(dict(normalize_width=True))
        val = normalizer("１２３")
        assert val == "123", val

    def test_width_letters(self):
        normalizer = settings.make_normalizer(dict(normalize_width=True))
        val = normalizer("ＡＢＣ")
        assert val == "ABC", val

    def test_width_and_case_letters(self):
        normalizer = settings.make_normalizer(dict(normalize_case=True,
                                                   normalize_width=True))
        val = normalizer("ＡＢＣ")
        assert val == "abc", val

    def test_width_katakana(self):
        normalizer = settings.make_normalizer(dict(normalize_width=True))
        val = normalizer("ｶｷｸ")
        assert val == "カキク", val

    def test_hira_hira(self):
        normalizer = settings.make_normalizer(dict(normalize_hira=True))
        val = normalizer("あいうえお")
        assert val == "アイウエオ", val.encode("utf-8")

    def test_hira_kata(self):
        normalizer = settings.make_normalizer(dict(normalize_hira=True))
        val = normalizer("ぴーす")
        assert val == "ピース", val.encode("utf-8")

    def test_hira_and_width(self):
        normalizer = settings.make_normalizer(dict(normalize_width=True,
                                                   normalize_hira=True))
        val = normalizer("ｶｷｸﾞかきぐ")
        assert val == "カキグカキグ", val.encode("utf-8")


@pytest.mark.legacy_port  # step 05: CherryPy configuration
class TestGetLocalConfig(unittest.TestCase):
    def test_favicon(self):
        config = settings_2x.get_local_config()
        favicon = config['/favicon.ico']
        assert favicon['tools.staticfile.on']
        filename = favicon['tools.staticfile.filename'].lower()
        expected = r"d:\dev\python\MemoryServes\MemoryServes\media\favicon.ico".lower()
        print(expected)
        assert filename == expected, filename

    def test_media(self):
        config = settings_2x.get_local_config()
        media = config['/media']
        assert media['tools.staticdir.on']
        dirname = media['tools.staticdir.dir'].lower()
        expected = r"d:\dev\python\MemoryServes\MemoryServes\media".lower()
        print(expected)
        assert dirname == expected, dirname


@pytest.mark.legacy_port  # step 05: CherryPy configuration
class TestGetGlobalConfig(unittest.TestCase):
    def setUp(self):
        self.old_waf = loc.we_are_frozen

    def tearDown(self):
        loc.we_are_frozen = self.old_waf

    def test_not_frozen(self):
        config = settings_2x.get_global_config()
        assert config["global"]["log.screen"], config

    def test_frozen(self):
        loc.we_are_frozen = lambda: True
        config = settings_2x.get_global_config()
        assert not config["global"]["log.screen"], config
        assert config["global"]['log.access_file'].endswith("access.log"), config


class TestGetPrefs:
    """2.x ``get_prefs``: preferences now come from the store, with ``settings.DEFAULTS``."""

    def test_normal(self, store):
        for key in "normalize_case normalize_hira normalize_width".split():
            assert store.get_setting(key) is not None, key

    def test_bogus_file(self, store):
        # 2.x: a missing prefs file gives the defaults. A new store has no settings rows.
        # (show_systray_icon is step 05's tray setting.)
        expected = {'normalize_hira': True,
                    'normalize_case': True,
                    'normalize_width': True,
                    'one_trans_per_source': False}
        for key, val in list(expected.items()):
            assert store.get_setting(key) == val, (key, val, store.get_setting(key))
        assert settings.DEFAULTS == expected


class TestSerializationPrefs:
    def test_serialize(self, tmp_path):
        from memoryserves.store import Store

        store = Store.open(tmp_path / "prefs.db")
        old_prefs = {key: store.get_setting(key) for key in settings.DEFAULTS}
        store.set_setting("spam", "egg")
        store.close()

        store = Store.open(tmp_path / "prefs.db")
        try:
            assert store.get_setting("spam") == "egg"
            for key, value in old_prefs.items():
                assert store.get_setting(key) == value, (key, value)
        finally:
            store.close()


class TestGetWeb(unittest.TestCase):
    @pytest.mark.legacy_port  # step 05: host configuration
    def test_get_host(self):
        host = settings_2x.get_host()
        expected = socket.gethostbyname(socket.gethostname())
        assert host == expected, (host, expected)

    def test_get_port(self):
        assert settings.PORT == 8765, settings.PORT


@pytest.mark.legacy_port  # step 05: command line
class TestGetCommandLineConfig(unittest.TestCase):
    """
    Tests for `get_command_line_config` function.
    """
    def test_port(self):
        settings_2x.Settings.PORT = 1
        options = settings_2x.get_command_line_config(settings_2x.get_get_config(), "--port 9500".split())
        settings_2x.reflect_command_line_options(options)
        assert settings_2x.Settings.PORT == 9500, settings_2x.Settings

    def test_threads(self):
        settings_2x.Settings.NUM_THREADS = 1
        options = settings_2x.get_command_line_config(settings_2x.get_get_config(), "--threads 10".split())
        settings_2x.reflect_command_line_options(options)
        assert settings_2x.Settings.NUM_THREADS == 10, settings_2x.Settings

    def test_echo(self):
        with mock.patch("memoryserves_2x.settings.pprint") as mpprint:
            options = settings_2x.get_command_line_config(settings_2x.get_get_config(), ["--echo-settings"])
            settings_2x.reflect_command_line_options(options)
            mpprint.pprint.assert_called_once_with(settings_2x.Settings.PREFERENCES)


