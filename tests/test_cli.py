"""``memoryserves-cli`` (contract C1): ``serve`` and ``reset-admin`` (step 05)."""

import threading
import urllib.error
import urllib.request

import pytest

from memoryserves import app, auth, cli
from memoryserves.store import Store


def prompts(monkeypatch, *answers):
    replies = iter(answers)
    asked = []

    def fake_getpass(prompt=""):
        asked.append(prompt)
        return next(replies)

    monkeypatch.setattr(cli.getpass, "getpass", fake_getpass)
    return asked


def open_store(folder):
    return Store.open(folder / app.STORE_NAME)


# ---------------------------------------------------------------------------- reset-admin


def test_reset_admin_creates_admin(tmp_path, monkeypatch, capsys):
    asked = prompts(monkeypatch, "s3cret", "s3cret")
    assert cli.main(["reset-admin", "--data-folder", str(tmp_path)]) == 0
    assert len(asked) == 2
    store = open_store(tmp_path)
    try:
        admin = store.get_user_by_name("admin")
        assert admin.role == "admin"
        assert auth.verify_password("s3cret", admin.password_hash) == (True, False)
        assert any("reset-admin" in entry.message for entry in store.list_log())
    finally:
        store.close()
    assert "Created the admin user" in capsys.readouterr().out


def test_reset_admin_resets_existing_admin_and_keeps_other_users(tmp_path, monkeypatch):
    store = open_store(tmp_path)
    old = store.create_user("admin", "user", "md5$00")
    store.create_user("bob", "user", auth.hash_password("bob"))
    privs = auth.default_privileges()
    privs["admin"]["site_admin"] = False
    store.set_setting("privileges", privs)
    store.close()
    prompts(monkeypatch, "new-pass", "new-pass")
    assert cli.main(["reset-admin", "--data-folder", str(tmp_path)]) == 0
    store = open_store(tmp_path)
    try:
        admin = store.get_user(old.id)
        assert admin.role == "admin"
        assert auth.verify_password("new-pass", admin.password_hash)[0]
        assert store.get_user_by_name("bob") is not None
        assert store.get_setting("privileges")["admin"]["site_admin"] is True
    finally:
        store.close()


@pytest.mark.parametrize("answers", [("a", "b"), ("", "")])
def test_reset_admin_refuses_mismatch_or_empty(tmp_path, monkeypatch, answers, capsys):
    prompts(monkeypatch, *answers)
    assert cli.main(["reset-admin", "--data-folder", str(tmp_path)]) == 1
    assert not (tmp_path / app.STORE_NAME).exists()
    assert capsys.readouterr().err


# ---------------------------------------------------------------------------- serve


def test_serve_starts_answers_and_stops(tmp_path, monkeypatch):
    started = []
    real_start = app.start

    def recording_start(*args, **kwargs):
        server = real_start(*args, **kwargs)
        started.append(server)
        return server

    monkeypatch.setattr(app, "start", recording_start)
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    data = tmp_path / "data"
    result = []
    thread = threading.Thread(
        target=lambda: result.append(
            cli.main(["serve", "--port", "0", "--host", "127.0.0.1", "--no-browser", "--data-folder", str(data)])
        ),
        daemon=True,
    )
    thread.start()
    for _ in range(200):
        if started:
            break
        thread.join(0.05)
    assert started, "server did not start"
    server = started[0]
    try:
        assert server.host == "127.0.0.1"
        assert server.port > 0
        opener = urllib.request.build_opener(NoRedirect)
        try:
            response = opener.open(f"http://127.0.0.1:{server.port}/", timeout=10)
            status = response.status
        except urllib.error.HTTPError as redirect:
            status = redirect.code
        assert status in (200, 303)
        assert app.already_running(server.port)
    finally:
        server.stop()
        thread.join(10)
    assert not thread.is_alive()
    assert result == [0]
    assert opened == []
    assert (data / app.STORE_NAME).exists()
    assert (tmp_path / "logs" / app.LOG_NAME).exists()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def test_serve_opens_running_instance_instead(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "already_running", lambda port: True)
    monkeypatch.setattr(app, "start", lambda *a, **k: pytest.fail("must not start a second server"))
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    assert cli.main(["serve", "--port", "8765", "--data-folder", str(tmp_path)]) == 0
    assert opened == ["http://127.0.0.1:8765/"]


def test_gui_entry_point_serves_with_tray(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "main", lambda argv: seen.append(argv) or 0)
    monkeypatch.setattr(app.sys, "argv", ["memoryserves.exe", "--port", "9000"])
    assert app.main() == 0
    assert seen == [["serve", "--tray", "--port", "9000"]]


def test_unknown_command_exits_with_usage(capsys):
    with pytest.raises(SystemExit):
        cli.main(["frobnicate"])
