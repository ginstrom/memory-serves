"""2.x ``cherrybase`` tests, ported to ``memoryserves.web.context``, ``web.downloads`` and
``auth`` (step 05).

``cherrybase`` was split: request helpers are ``web.context``, the Felix XML helpers
(``to_date``, ``replacer``) are ``web.downloads``, user roles and attribution are ``auth``
(``role_for``, ``attribute_user``). Messages are now ``(kind, text)`` pairs rendered escaped,
not HTML strings, and the log goes to the store. 2.x named anonymous edits after the server's
computer name when the client IP was the server's own (``Ryan``/``Ryan-PC`` in these tests);
3.x uses a user's stored ``ip`` and otherwise ``anonymous`` (C4), so ``TestGetUserName`` checks
that instead. ``test_time`` (a ``time.struct_time``) is deleted: the store only holds datetimes.
"""

import datetime

import pytest

from memoryserves import auth
from memoryserves.model import User
from memoryserves.web import downloads


class TestGetUserRole:
    def test_no_user(self):
        assert auth.role_for(None) == "anon"

    def test_user_admin(self):
        assert auth.role_for(User(1, "x", "admin", "")) == "admin"


def test_log_mem_failure(app_client, store):
    store.create_user("admin", "admin", auth.hash_password("pw"))
    app_client.login("admin", "pw")
    app_client.submit("/records/delete/1/1", {"next": "/"})
    assert [e.message for e in store.list_log()][0] == "Memory with id: 1 not found"


class TestToDate:
    def test_datetime(self):
        assert downloads.to_date(datetime.datetime(2009, 10, 10, 11, 11, 11)) == "2009/10/10 11:11:11"

    def test_aware_utc_is_shown_in_local_time(self):
        when = datetime.datetime(2009, 10, 10, 11, 11, 11, tzinfo=datetime.UTC)
        assert downloads.to_date(when) == when.astimezone().strftime("%Y/%m/%d %H:%M:%S")

    def test_none_is_now(self):
        assert downloads.to_date(None).startswith(str(datetime.date.today().year))


class TestMessages:
    def test_add_plain(self, app_client, store):
        store.create_user("admin", "admin", auth.hash_password("pw"))
        app_client.login("admin", "pw")
        assert "Welcome, admin." in app_client.get("/help").text

    def test_get_clears(self, app_client, store):
        store.create_user("admin", "admin", auth.hash_password("pw"))
        app_client.login("admin", "pw")
        app_client.get("/help")
        assert "Welcome, admin." not in app_client.get("/help").text


class TestInitContext:
    def test_logged_in(self, app_client, store):
        store.create_user("admin", "admin", auth.hash_password("pw"))
        body = app_client.get("/help").text
        assert "Log In" in body and "Log Out" not in body


class TestReplacer:
    def test_empty(self):
        assert downloads.replacer("") == ""

    def test_normal(self):
        assert downloads.replacer("foo") == "foo"

    def test_tab(self):
        assert downloads.replacer("\t") == "&#9;"

    def test_japanese(self):
        assert downloads.replacer("日本語") == "日本語"


class TestLog:
    @pytest.mark.parametrize("severity", ["info", "warn", "error"])
    def test_severity(self, store, severity):
        store.add_log(severity, f"You have been {severity}ed")
        (entry,) = store.list_log()
        assert (entry.severity, entry.message) == (severity, f"You have been {severity}ed")


class TestGetUserName:
    def test_nosession(self, store):
        assert auth.attribute_user(None, "", store) == "anonymous"

    def test_session_user(self, store):
        fred = store.create_user("Fred", "user", "x")
        assert auth.attribute_user(fred, "1.1.1.1", store) == "Fred"

    def test_session_no_user_ip_match(self, store):
        store.create_user("Ryan", "user", "x", ip="10.0.0.5")
        assert auth.attribute_user(None, "10.0.0.5", store) == "Ryan"

    def test_session_nouser_ip_nomatch(self, store):
        store.create_user("Ryan", "user", "x", ip="10.0.0.5")
        assert auth.attribute_user(None, "1.1.1.1", store) == "anonymous"
