"""2.x ``main`` tests (home, help, preferences, exit and the CherryPy wiring), ported to the web
UI and ``memoryserves.app`` (step 05).

Changed on purpose (step 05 design): ``backdoor`` is gone (``test_backdoor`` now checks the 404);
``exit`` is POST + CSRF and calls ``AppState.request_quit`` instead of setting
``model.SHOULD_QUIT``; the data folder is no longer a web preference. 2.x's
``response.timeout = 1200`` is not ported: CherryPy 18 has no response timeout monitor.
"""

import pytest

from memoryserves import app, auth
from memoryserves.web.main import Root

PW = "secret"


@pytest.fixture
def george(store):
    return store.create_user("George", "admin", auth.hash_password(PW))


class TestAdminPrefs:
    def test_edit(self, app_client, store, george):
        app_client.login("George", PW)
        response = app_client.submit("/editprefs", {"case": "", "width": "on", "hira": "", "systray": "on"})
        assert response.location == "/"
        assert store.get_setting("normalize_case") is False
        assert store.get_setting("normalize_width") is True
        assert store.get_setting("normalize_hira") is False
        assert "Changed preferences" in app_client.get("/").text

    def test_preferences(self, app_client, george):
        app_client.login("George", PW)
        body = app_client.get("/preferences/").text
        assert "<title>Memory Serves :: Preferences</title>" in body
        assert "<h1>Edit Preferences</h1>" in body


class TestConfigureApplication:
    def test_mounted(self, app_state):
        tree = app.build_tree(app_state)
        root = tree.apps[""]
        assert isinstance(root.root, Root)
        assert root.config["/favicon.ico"]["tools.staticfile.on"] is True
        assert root.config["/"]["tools.sessions.on"] is True
        assert root.config["/"]["tools.ms_csrf.on"] is True

    def test_server(self, tmp_path, monkeypatch):
        """``start`` configures the server (2.x: socket timeout 120 s, the thread pool)."""
        updates = {}
        monkeypatch.setattr(app.cherrypy.config, "update", updates.update)
        monkeypatch.setattr(app.cherrypy.engine, "start", lambda: None)
        monkeypatch.setattr(type(app.cherrypy.server), "bound_addr", property(lambda self: ("127.0.0.1", 4321)))
        server = app.start(tmp_path / "data", host="127.0.0.1", port=0)
        try:
            assert updates["server.socket_timeout"] == 120
            assert updates["server.socket_host"] == "127.0.0.1"
            assert updates["engine.autoreload.on"] is False
            assert updates["server.thread_pool"] == 5
            assert server.port == 4321
        finally:
            server.close()


class TestMemoryServesApp:
    def test_index_user(self, app_client, george):
        body = app_client.get("/").text
        assert "<title>Memory Serves :: Home</title>" in body
        assert "Memory Serves is now running at" in body
        assert "http://127.0.0.1:8765/" in body
        assert "Normalize case:" in body

    def test_index_nouser(self, app_client):
        response = app_client.get("/")
        assert response.location == "/users/welcome"

    def test_help(self, app_client):
        assert "<title>Memory Serves :: Help</title>" in app_client.get("/help").text


class TestAdminExit:
    def test_backdoor(self, app_client, app_state, george):
        assert app_client.get("/backdoor").status == 404
        assert app_state.quit_requests == []

    def test_exit_not_admin(self, app_client, app_state, george):
        response = app_client.submit("/exit")
        assert response.location == "/"
        assert "You must be an admin to exit the program." in app_client.get("/").text
        assert app_state.quit_requests == []

    def test_exit(self, app_client, app_state, george):
        app_client.login("George", PW)
        body = app_client.submit("/exit").text
        assert "<title>Memory Serves :: System Exit</title>" in body
        assert app_state.quit_requests == [True]
