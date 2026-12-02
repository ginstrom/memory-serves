#coding: UTF8
"""
2.x settings tests. Step 03 ports the normalizer, the preference defaults and storing
preferences (now ``Store`` settings instead of a pickled prefs file). Step 05 ports the CherryPy
configuration (``app.web_config``), the host (``app.lan_host``) and the command line
(``memoryserves-cli serve``). Deleted in step 05: ``TestGetGlobalConfig`` (2.x logged to the
screen unless frozen; 3.x always logs to the C9 log file, ``log.screen`` off) and ``test_echo``
(``--echo-settings`` printed the pickled preferences; they are on the home page now).
"""

import ipaddress
import unittest

from memoryserves import app, cli
from memoryserves import settings
from memoryserves.web import STATIC_DIR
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


class TestGetLocalConfig:
    def test_favicon(self, app_state):
        favicon = app.web_config(app_state)["/favicon.ico"]
        assert favicon["tools.staticfile.on"]
        assert favicon["tools.staticfile.filename"] == str(STATIC_DIR / "favicon.ico")

    def test_media(self, app_state):
        media = app.web_config(app_state)["/media"]
        assert media["tools.staticdir.on"]
        assert media["tools.staticdir.dir"] == str(STATIC_DIR)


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
    def test_get_host(self):
        """2.x showed ``gethostbyname(gethostname())``; 3.x asks the routing table (no packets)."""
        ipaddress.ip_address(app.lan_host())

    def test_get_port(self):
        assert settings.PORT == 8765, settings.PORT


class TestGetCommandLineConfig:
    """2.x ``get_command_line_config``: now ``memoryserves-cli serve`` options."""

    def test_port(self):
        args = cli.build_parser().parse_args("serve --port 9500".split())
        assert args.port == 9500

    def test_default_port(self):
        assert cli.build_parser().parse_args(["serve"]).port == 8765

    def test_threads(self):
        args = cli.build_parser().parse_args("serve --threads 10".split())
        assert args.threads == 10

    def test_default_threads(self):
        assert cli.build_parser().parse_args(["serve"]).threads == settings.NUM_THREADS
