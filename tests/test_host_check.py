"""The ``Host`` header check against DNS rebinding (review finding 1).

A web page on another site can point its own name at this server's address and then read and
write through the visitor's browser; that request carries the other site's name in ``Host``.
The web UI and the API answer only to an IP address, ``localhost``, this computer's name (short
or full), the configured host, and the extra names in the ``allowed_hosts`` setting.
"""

import json
import socket

import pytest

from memoryserves import auth, hosts

V1 = "/api/v1"
PASSWORD = "pw-for-tests"
FOREIGN = ["rebind.attacker.example", "rebind.attacker.example:8765", "tmserver.attacker.example",
           "localhost.attacker.example", "127.0.0.1.attacker.example", "evil:8765",
           # malformed (review follow-up 2): text after "]" that isn't a port, and a path-like name
           "[::1]rebind.attacker.example", "[::1]rebind.attacker.example:8765", "[::1]:80x",
           "rebind.attacker.example/.localhost", "rebind.attacker.example/.localhost:8765",
           "tmserver/.localhost", "a b.localhost", "tmserver.local.attacker.example"]  # fmt: skip


@pytest.fixture(autouse=True)
def computer_names(monkeypatch):
    """This computer is ``TMServer`` in ``corp.example`` for these tests."""
    monkeypatch.setattr(hosts, "computer_names", lambda: frozenset({"tmserver", "tmserver.corp.example"}))


@pytest.fixture
def mem(store):
    memory = store.create_memory({"name": "Secret", "memtype": "m"})
    store.upsert_record(memory.id, {"source": "confidential", "trans": "secret"})
    return memory


def web(client, host, path="/help", **kwargs):
    return client.request("GET", path, headers={"Host": host}, **kwargs)


def api(client, host, path="/memories", method="GET", body=None, **kwargs):
    raw = json.dumps(body).encode() if body is not None else b""
    return client.request(method, V1 + path, headers={"Host": host}, json_body=raw, **kwargs)


ALLOWED = [
    "127.0.0.1", "127.0.0.1:8765", "192.168.1.20:8765", "10.0.2.15", "[::1]:8765", "[::1]", "[fe80::1]:8765",
    "localhost", "localhost:8765", "LocalHost:8765", "localhost.",
    "tmserver", "TMSERVER:8765", "tmserver.corp.example", "TMServer.Corp.Example:8765", "tmserver.",
    # the computer's mDNS name (review follow-up 4)
    "tmserver.local", "TMServer.LOCAL:8765", "tmserver.local.",
]  # fmt: skip


@pytest.mark.parametrize("host", ALLOWED)
def test_ip_addresses_localhost_and_the_computer_name_are_served_on_the_web(app_client, host):
    assert web(app_client, host).status == 200


@pytest.mark.parametrize("host", ALLOWED)
def test_ip_addresses_localhost_and_the_computer_name_are_served_on_the_api(app_client, mem, host):
    response = api(app_client, host)
    assert response.status == 200
    assert json.loads(response.body)["memories"][0]["name"] == "Secret"


@pytest.mark.parametrize("host", FOREIGN)
def test_a_foreign_host_name_gets_a_plain_400_page_on_the_web(app_client, mem, host):
    response = web(app_client, host, f"/memories/browse/{mem.id}/1")
    assert response.status == 400
    assert response.header("Content-Type").startswith("text/html")
    assert "host name" in response.text
    assert "confidential" not in response.text
    assert not response.header_values("Set-Cookie")  # rejected before any session is made


@pytest.mark.parametrize("host", FOREIGN)
def test_a_foreign_host_name_gets_a_json_400_on_the_api(app_client, mem, host):
    response = api(app_client, host, f"/memories/{mem.id}/records")
    assert response.status == 400
    assert response.header("Content-Type").startswith("application/json")
    error = json.loads(response.body)["error"]
    assert error["code"] == "bad_request"
    assert "host name" in error["message"]
    assert b"confidential" not in response.body


def test_a_foreign_host_name_cannot_write_through_the_api(app_client, store, mem):
    response = api(app_client, "rebind.attacker.example", f"/memories/{mem.id}/records", "POST",
                   {"source": "x", "trans": "injected"})  # fmt: skip
    assert response.status == 400
    assert [r.trans for r in store.find_records(mem.id, lambda r: True, None)] == ["secret"]


def test_a_foreign_host_name_cannot_post_web_forms(app_client, store):
    store.create_user("admin", "admin", auth.hash_password(PASSWORD))
    app_client.login("admin", PASSWORD)
    token = app_client.token()
    response = app_client.request("POST", "/memories/submitcreate", {"name": "Evil", "csrf_token": token},
                                  headers={"Host": "rebind.attacker.example"})  # fmt: skip
    assert response.status == 400
    assert store.list_memories() == []


@pytest.mark.parametrize("path", ["/media/style.css", "/favicon.ico", "/jsonapi/whatever", "/api/old"])
def test_static_files_and_the_gone_paths_are_checked_too(app_client, path):
    assert app_client.request("GET", path, headers={"Host": "rebind.attacker.example"}).status == 400
    assert app_client.request("GET", path, headers={"Host": "localhost"}).status in (200, 410)


@pytest.mark.parametrize("header", ["", ":8765", "[]:8765"])
def test_an_empty_host_name_is_refused(app_client, header):
    assert web(app_client, header).status == 400
    assert api(app_client, header).status == 400


def test_a_request_without_a_host_header_is_served(app_client, mem):
    """HTTP/1.0 allows a request without ``Host``. Browsers always send one, so such a request
    can't come from a rebinding page; it is served (HTTP/1.1 requires ``Host``: CherryPy says 400)."""
    assert app_client.request("GET", "/help", headers={"Host": None}, protocol="HTTP/1.0").status == 200
    response = app_client.request("GET", V1 + "/memories", headers={"Host": None}, protocol="HTTP/1.0")
    assert response.status == 200


def test_the_configured_host_is_served(app_client, app_state):
    app_state.host = "MS.Office.Example"
    assert web(app_client, "ms.office.example:8765").status == 200
    assert api(app_client, "ms.office.example").status == 200


def test_names_in_the_allowed_hosts_setting_are_served(app_client, store):
    assert web(app_client, "tm.corp.example").status == 400
    store.set_setting("allowed_hosts", ["TM.corp.example", "translation-memory"])
    for host in ("tm.corp.example", "TM.CORP.EXAMPLE:8765", "translation-memory"):
        assert web(app_client, host).status == 200, host
        assert api(app_client, host).status == 200, host
    assert web(app_client, "other.corp.example").status == 400


def test_the_real_computer_name_is_served(app_client, monkeypatch):
    monkeypatch.undo()
    assert web(app_client, socket.gethostname()).status == 200
    assert web(app_client, socket.gethostname().upper() + ":8765").status == 200


def test_computer_names_are_the_short_and_full_names_lowercased(monkeypatch):
    monkeypatch.undo()
    hosts.computer_names.cache_clear()
    monkeypatch.setattr(hosts.socket, "gethostname", lambda: "TMServer")
    monkeypatch.setattr(hosts.socket, "getfqdn", lambda: "TMServer.Corp.Example.")
    try:
        assert hosts.computer_names() == frozenset({"tmserver", "tmserver.corp.example"})
    finally:
        hosts.computer_names.cache_clear()


# ---------------------------------------------------------------------------- the setting on the Preferences page


def test_an_admin_sets_the_allowed_host_names_on_the_preferences_page(app_client, store):
    store.create_user("admin", "admin", auth.hash_password(PASSWORD))
    app_client.login("admin", PASSWORD)
    page = app_client.get("/preferences")
    assert 'name="allowed_hosts"' in page.text
    app_client.submit("/editprefs", {"allowed_hosts": " TM.corp.example\r\n\r\ntranslation-memory, other "})
    assert store.get_setting("allowed_hosts") == ["tm.corp.example", "translation-memory", "other"]
    assert "tm.corp.example" in app_client.get("/preferences").text
    assert web(app_client, "translation-memory:8765").status == 200


def test_preferences_without_the_field_keep_the_allowed_host_names(app_client, store):
    store.create_user("admin", "admin", auth.hash_password(PASSWORD))
    store.set_setting("allowed_hosts", ["tm.corp.example"])
    app_client.login("admin", PASSWORD)
    app_client.submit("/editprefs", {"case": "on"})
    assert store.get_setting("allowed_hosts") == ["tm.corp.example"]


@pytest.mark.parametrize("bad", ["bad!name", "a/b", "http://x", "[::1]x", "x" * 254])
def test_bad_host_names_are_refused_on_the_preferences_page(app_client, store, bad):
    store.create_user("admin", "admin", auth.hash_password(PASSWORD))
    app_client.login("admin", PASSWORD)
    response = app_client.submit("/editprefs", {"allowed_hosts": f"good.example\n{bad}"})
    assert response.status == 303
    assert store.get_setting("allowed_hosts") is None
    assert "not a host name" in app_client.get("/preferences").text


# ---------------------------------------------------------------------------- import-failed mode and the import route


def test_import_failed_mode_checks_the_host_without_a_store(app_client, app_state):
    app_state.store = None
    assert web(app_client, "rebind.attacker.example", "/").status == 400
    assert web(app_client, "127.0.0.1:8765", "/").status == 503
    assert api(app_client, "rebind.attacker.example", "/info").status == 400
    assert api(app_client, "localhost", "/info").status == 200


def test_the_import_route_still_trusts_only_local_host_names(app_client):
    """The global check lets the computer's name through; the 2.x import's loopback trust still
    needs a loopback name or the configured host (``import_failed.from_server_computer``)."""
    assert web(app_client, "127.0.0.1:8765", "/admin/importlegacy").status == 200
    assert web(app_client, "tmserver:8765", "/admin/importlegacy").status == 403
    assert web(app_client, "rebind.attacker.example", "/admin/importlegacy").status == 400


def test_the_import_routes_host_parser_refuses_malformed_hosts():
    """``hosts.host_name`` feeds the import route's loopback trust too (review follow-up 2)."""
    from memoryserves.web import import_failed

    for header in ("[::1]rebind.attacker.example", "rebind.attacker.example/.localhost", "[::1]:80x"):
        assert not import_failed.is_local_host(hosts.host_name(header), "127.0.0.1"), header
    assert hosts.host_name("[::1]:8765") == "::1" and hosts.host_name("Localhost:8765") == "localhost"
