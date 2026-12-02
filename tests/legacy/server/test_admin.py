"""2.x ``admin`` tests (users, login, permissions, log), ported to the web UI on the store and
``auth`` (step 05).

The 2.x tests called ``admin.Users``/``Log``/``Admin`` with ``fake_cherrypy`` and checked the
template name, redirect target and session messages. The port goes through ``app_client``.
Changed on purpose (step 05 design): passwords are ``auth`` hashes, not ``make_hash``; delete,
log out and clear log are POST forms; a failed login no longer says whether the user exists.
Deleted: ``TestUserById`` (``admin.user_by_id`` searched the 2.x user dict; the store has
``get_user``) and ``test_clear_raises`` (2.x swallowed an exception from ``Data.log``).
"""

import pytest

from memoryserves import auth
from memoryserves.web import admin

PW = "secret"


@pytest.fixture
def ryan(store):
    return store.create_user("ryan", "admin", auth.hash_password(PW))


@pytest.fixture
def as_admin(app_client, ryan):
    app_client.login("ryan", PW)
    return app_client


@pytest.fixture
def plain(store):
    return store.create_user("ted", "user", auth.hash_password(PW))


def messages(client, path="/help"):
    return client.get(path).text


class TestUsers:
    def test_index_no_users_page(self, as_admin, store):
        body = as_admin.get("/users/").text
        assert "<h1>Memory Serves Users</h1>" in body
        assert body.count('href="/users/view/1"') == 3  # nav link, name link and View link

    def test_index_context(self, as_admin, ryan):
        assert '<a href="/users/view/1">ryan</a>' in as_admin.get("/users/").text

    def test_add_not_admin(self, app_client, ryan):
        response = app_client.get("/users/add")
        assert response.location.startswith("/users/login/")

    def test_add(self, as_admin):
        assert "<h1>Add User</h1>" in as_admin.get("/users/add").text

    def test_welcome(self, app_client):
        assert "<h1>Welcome to Memory Serves</h1>" in app_client.get("/users/welcome").text

    def test_submitwelcome(self, app_client, store):
        response = app_client.submit("/users/submitwelcome", {"name": "ryan", "password": PW, "confirm": PW})
        assert response.location == "/"
        (user,) = store.list_users()
        assert (user.name, user.role) == ("ryan", "admin")
        assert auth.verify_password(PW, user.password_hash)[0]
        assert "Successfully created admin account for ryan." in messages(app_client)

    def test_submitwelcome_no_name(self, app_client, store):
        response = app_client.submit("/users/submitwelcome", {"name": "", "password": PW, "confirm": PW})
        assert response.location == "/users/welcome"
        assert store.list_users() == []

    def test_submitwelcome_no_password(self, app_client, store):
        response = app_client.submit("/users/submitwelcome", {"name": "secret", "password": "", "confirm": PW})
        assert response.location == "/users/welcome"
        assert store.list_users() == []

    def test_index_passwords_dont_match(self, app_client, store):
        response = app_client.submit("/users/submitwelcome", {"name": "secret", "password": "public", "confirm": PW})
        assert response.location == "/users/welcome"
        assert "Passwords did not match" in messages(app_client)
        assert store.list_users() == []

    def test_logout(self, as_admin):
        response = as_admin.submit("/users/logout", {"next": "/spam"})
        assert response.location == "/spam"
        assert "You have been logged out." in messages(as_admin)
        assert "Log In" in as_admin.get("/help").text

    def test_view(self, as_admin, ryan):
        body = as_admin.get(f"/users/view/{ryan.id}").text
        assert "<title>Memory Serves :: View User ryan</title>" in body
        assert '<h1>User "ryan"</h1>' in body

    def test_login(self, app_client):
        body = app_client.get("/users/login/", {"next": "/foo"}).text
        assert "<title>Memory Serves :: Log in</title>" in body
        assert 'name="next" value="/foo"' in body

    def test_submitlogin_nouser(self, app_client):
        response = app_client.submit("/users/submitlogin", {"next": "/foo", "name": "ryan", "password": PW})
        assert response.location == "/users/login/?next=%2Ffoo"
        assert admin.LOGIN_FAILED in messages(app_client)

    def test_submitlogin_passwords_dontmatch(self, app_client, ryan):
        response = app_client.submit("/users/submitlogin", {"next": "/foo", "name": "ryan", "password": "nope"})
        assert response.location == "/users/login/?next=%2Ffoo"
        assert admin.LOGIN_FAILED in messages(app_client)

    def test_submitlogin_passwords_match(self, app_client, ryan):
        response = app_client.submit("/users/submitlogin", {"next": "/foo", "name": "ryan", "password": PW})
        assert response.location == "/foo"
        body = messages(app_client)
        assert "Welcome, ryan." in body
        assert f'<a href="/users/view/{ryan.id}">ryan</a>' in body

    def test_permissions_not_admin(self, app_client, ryan):
        assert app_client.get("/users/permissions").location.startswith("/users/login/")

    def test_permissions(self, as_admin):
        assert "<h1>Configure User Permissions</h1>" in as_admin.get("/users/permissions").text

    def test_submit_permissions_not_admin(self, app_client, store, ryan):
        response = app_client.submit("/users/submitpermissions", {"anon.site_admin": "on"})
        assert response.location.startswith("/users/login/")
        assert store.get_setting("privileges") is None

    def test_submit_permissions(self, as_admin, store):
        response = as_admin.submit("/users/submitpermissions", {"guest.rec_create": "on"})
        assert response.location == "/users/"
        assert "Configured user preferences" in messages(as_admin)
        assert store.get_setting("privileges")["guest"]["rec_create"]


class TestUsersSubmitAdd:
    def test_not_admin(self, app_client, store, ryan):
        response = app_client.submit("/users/submitadd", {"name": "ted", "password": PW, "confirm": PW, "role": "user"})
        assert response.location.startswith("/users/login/")
        assert "User role anon not authorized for privilege site_admin" in messages(app_client, response.location)
        assert store.get_user_by_name("ted") is None

    def test_passwords_dont_match(self, as_admin, store):
        response = as_admin.submit("/users/submitadd", {"name": "ted", "password": "public", "confirm": PW, "role": "user"})
        assert response.location == "/users/add"
        assert store.get_user_by_name("ted") is None

    def test_success(self, as_admin, store):
        response = as_admin.submit("/users/submitadd", {"name": "ted", "password": PW, "confirm": PW, "role": "user"})
        ted = store.get_user_by_name("ted")
        assert response.location == f"/users/view/{ted.id}"
        assert ted.role == "user"


class TestUsersSubmitEdit:
    def test_not_logged_in(self, app_client, store, ryan):
        response = app_client.submit(f"/users/submitedit/{ryan.id}", {"name": "x", "password": PW, "confirm": PW})
        assert response.location.startswith("/users/login/")
        assert "You must be logged in to edit account info." in messages(app_client)
        assert store.get_user(ryan.id).name == "ryan"

    def test_not_admin(self, app_client, store, ryan, plain):
        app_client.login("ted", PW)
        response = app_client.submit(f"/users/submitedit/{ryan.id}", {"name": "x", "password": PW, "confirm": PW})
        assert response.location == "/"
        assert "You must be an admin to edit another user&#39;s account." in messages(app_client)
        assert store.get_user(ryan.id).name == "ryan"

    def test_not_admin_switch_to_admin(self, app_client, store, ryan, plain):
        app_client.login("ted", PW)
        response = app_client.submit(f"/users/submitedit/{plain.id}", {"name": "ted", "role": "admin"})
        assert response.location == f"/users/edit/{plain.id}"
        assert "You cannot change your role." in messages(app_client)
        assert store.get_user(plain.id).role == "user"

    def test_passwords_dont_match(self, as_admin, store, plain):
        response = as_admin.submit(f"/users/submitedit/{plain.id}", {"name": "ted", "password": "public", "confirm": PW})
        assert response.location == f"/users/edit/{plain.id}"
        assert "Passwords did not match" in messages(as_admin)

    def test_success(self, as_admin, store, plain):
        response = as_admin.submit(f"/users/submitedit/{plain.id}",
                                   {"name": "teddy", "password": "new", "confirm": "new", "role": "guest"})
        assert response.location == f"/users/view/{plain.id}"
        edited = store.get_user(plain.id)
        assert (edited.name, edited.role) == ("teddy", "guest")
        assert auth.verify_password("new", edited.password_hash)[0]


class TestUsersDb:
    def test_edit_not_admin(self, app_client, ryan, plain):
        app_client.login("ted", PW)
        assert app_client.get(f"/users/edit/{ryan.id}").location == "/"

    def test_edit(self, as_admin, plain):
        body = as_admin.get(f"/users/edit/{plain.id}").text
        assert 'value="ted"' in body
        assert '<option value="user" selected>User</option>' in body

    def test_edit_not_logged_in(self, app_client, ryan):
        assert app_client.get(f"/users/edit/{ryan.id}").location.startswith("/users/login/")

    def test_delete_not_admin(self, app_client, store, ryan):
        response = app_client.submit(f"/users/delete/{ryan.id}")
        assert "User role anon not authorized for privilege site_admin" in messages(app_client, response.location)
        assert store.get_user(ryan.id) is not None

    def test_delete(self, as_admin, store, plain):
        response = as_admin.submit(f"/users/delete/{plain.id}")
        assert response.location == "/users/"
        assert store.get_user(plain.id) is None
        assert [u.name for u in store.list_users()] == ["ryan"]


class TestLog:
    def test_index(self, as_admin):
        assert "<h1>Memory Serves Log</h1>" in as_admin.get("/log/").text

    def test_clear(self, as_admin, store):
        store.add_log("info", "something")
        response = as_admin.submit("/log/clear")
        assert response.location == "/log/"
        assert store.list_log() == []
        assert "Cleared log." in messages(as_admin)

    def test_clear_not_admin(self, app_client, store, ryan):
        store.add_log("info", "something")
        app_client.submit("/log/clear")
        assert len(store.list_log()) == 1

    def test_errorlog_page(self, as_admin):
        assert "<h1>Memory Serves Error Log</h1>" in as_admin.get("/log/errorlog").text

    def test_errorlog_context(self, as_admin):
        assert "<title>Memory Serves :: Server Error Log</title>" in as_admin.get("/log/errorlog").text

    def test_serverlog_page(self, as_admin):
        assert "<h1>Memory Serves Access Log</h1>" in as_admin.get("/log/serverlog").text

    def test_serverlog_context(self, as_admin):
        assert "<title>Memory Serves :: Server Access Log</title>" in as_admin.get("/log/serverlog").text


class TestSetPrivs:
    def setup_method(self):
        self.privs = auth.default_privileges()

    def granted(self):
        return sorted((r, a) for r in self.privs for a in self.privs[r] if self.privs[r][a])

    def test_empty(self):
        admin.set_privs(self.privs, {})
        assert self.granted() == []

    def test_set_one(self):
        admin.set_privs(self.privs, {"admin.tm_create": "on"})
        assert self.granted() == [("admin", "tm_create")]

    def test_set_two(self):
        admin.set_privs(self.privs, {"admin.tm_create": "on", "guest.rec_create": "on"})
        assert self.granted() == [("admin", "tm_create"), ("guest", "rec_create")]


class TestAdmin:
    def test_index(self, as_admin):
        assert "<h1>Memory Serves Admin Interface</h1>" in as_admin.get("/admin/").text
