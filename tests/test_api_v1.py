"""JSON API v1 (contract C5) through the shared ``app_client`` harness (C1).

One test (at least) per C5 row except the export rows (step 08), per error code, and per
carried 2.x behavior; see the step 07 execution record for the 2.x test mapping.
"""

import json
import logging

import cherrypy
import pytest

from memoryserves import __version__, auth
from memoryserves.api_v1 import GONE_MESSAGE, IMPORT_FAILED

V1 = "/api/v1"
ADMIN_PW = "admin-pass"
USER_PW = "user-pass"


class Api:
    """JSON calls on top of ``app_client``."""

    def __init__(self, client):
        self.client = client
        self.token: str | None = None

    def call(self, method, path, body=None, *, token=..., raw: bytes | None = None, headers=None, remote_addr=None,
             content_type=None):
        hdrs = dict(headers or {})
        token = self.token if token is ... else token
        if token is not None:
            hdrs["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else b"")
        response = self.client.request(method, path, headers=hdrs, remote_addr=remote_addr, json_body=data,
                                       content_type=content_type)
        response.json = json.loads(response.body.decode("utf-8")) if response.body else None
        return response

    def login(self, username, password):
        response = self.call("POST", f"{V1}/login", {"username": username, "password": password}, token=None)
        assert response.status == 200, response.json
        self.token = response.json["token"]
        return response


@pytest.fixture
def api(app_client):
    return Api(app_client)


@pytest.fixture
def users(store):
    admin = store.create_user("admin", "admin", auth.hash_password(ADMIN_PW))
    user = store.create_user("translator", "user", auth.hash_password(USER_PW))
    return admin, user


@pytest.fixture
def mem(store):
    return store.create_memory({"name": "Main", "memtype": "m", "source_language": "Japanese",
                                "target_language": "English"})  # fmt: skip


def add(store, memory_id, source, trans, **fields):
    return store.upsert_record(memory_id, {"source": source, "trans": trans, **fields})[0]


def error_of(response):
    assert response.header("Content-Type").startswith("application/json"), response.header("Content-Type")
    return response.json["error"]["code"]


# ---------------------------------------------------------------------------- info, transport


def test_info(api, store):
    response = api.call("GET", f"{V1}/info")
    assert response.status == 200
    assert response.header("Content-Type") == "application/json; charset=utf-8"
    assert response.json == {
        "product": "Memory Serves", "version": __version__, "api_version": 1,
        "normalize": {"case": True, "width": True, "hira": True},
        "one_trans_per_source": False, "max_results": 20,
    }  # fmt: skip
    store.set_setting("normalize_case", False)
    store.set_setting("one_trans_per_source", True)
    info = api.call("GET", f"{V1}/info/").json
    assert info["normalize"]["case"] is False and info["one_trans_per_source"] is True


def test_api_sets_no_cookies_and_ignores_csrf(api, mem):
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b"})
    assert response.status == 201  # anon may create; no CSRF token needed
    assert response.header_values("Set-Cookie") == []


def test_unknown_v1_path_is_json_404(api):
    for path in ("/nothing", "/memories/1/exports", "/memories/abc", "", "/export/all"):
        response = api.call("GET", f"{V1}{path}")
        assert response.status == 404, path
        assert error_of(response) == "not_found"


def test_wrong_method_on_a_known_path_is_405_bad_request(api, mem):
    response = api.call("DELETE", f"{V1}/info")
    assert response.status == 405
    assert error_of(response) == "bad_request"


@pytest.mark.parametrize("path", ["/api/mems/1/", "/api/", "/api", "/api/v2/info", "/jsonapi/mems/1/",
                                  "/jsonapi/", "/api/v1x/info"])  # fmt: skip
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_old_api_paths_are_gone(api, path, method):
    response = api.call(method, path)
    assert response.status == 410
    assert response.json == {"error": {"code": "gone", "message": GONE_MESSAGE}}
    assert "/api/v1/" in response.json["error"]["message"]


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe{}", b"[1, 2]", b'"text"'])
def test_bad_bodies_are_400(api, mem, raw):
    response = api.call("POST", f"{V1}/memories/{mem.id}/search", raw=raw)
    assert response.status == 400
    assert error_of(response) == "bad_request"


def test_unknown_request_fields_are_ignored(api, mem):
    response = api.call("POST", f"{V1}/memories/{mem.id}/records",
                        {"source": "s", "trans": "t", "id": 999, "memory_id": 7, "colour": "red"})  # fmt: skip
    assert response.status == 201
    assert response.json["memory_id"] == mem.id and response.json["id"] != 999


def test_an_unexpected_exception_is_a_json_500_without_the_traceback(api, store, mem, monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(store, "list_memories", boom)
    with caplog.at_level(logging.ERROR):
        response = api.call("GET", f"{V1}/memories")
    assert response.status == 500
    assert error_of(response) == "internal"
    assert "secret internals" not in response.text and "Traceback" not in response.text
    assert "secret internals" in caplog.text


@pytest.mark.parametrize("failure,status,code", [
    (RuntimeError("escaped"), 500, "internal"),
    (cherrypy.HTTPError(413, "too big"), 413, "bad_request"),
    (cherrypy.NotFound(), 404, "not_found"),
])  # fmt: skip
def test_errors_that_escape_the_entry_point_are_json(api, monkeypatch, failure, status, code):
    from memoryserves import api_v1

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(api_v1, "dispatch", fail)
    response = api.call("GET", f"{V1}/info")
    assert response.status == status
    assert error_of(response) == code
    assert "<html" not in response.text.lower() and "escaped" not in response.text


def test_import_failed_mode(app_client):
    app_client.state.store = None
    api = Api(app_client)
    assert api.call("GET", f"{V1}/info").status == 200
    for method, path in (("GET", "/memories"), ("POST", "/login"), ("GET", "/memories/1/records/1"),
                         ("POST", "/memories/1/search")):  # fmt: skip
        response = api.call(method, f"{V1}{path}", {})
        assert response.status == 500, path
        assert response.json == {"error": {"code": "internal", "message": IMPORT_FAILED}}


# ---------------------------------------------------------------------------- login, tokens


def test_login_returns_a_token_and_the_user(api, users):
    response = api.login("translator", USER_PW)
    assert response.json["user"] == {"name": "translator", "role": "user"}
    assert len(response.json["token"]) >= 40


@pytest.mark.parametrize("username,password", [("translator", "wrong"), ("nobody", USER_PW)])
def test_bad_login_is_401_with_one_message(api, users, username, password):
    response = api.call("POST", f"{V1}/login", {"username": username, "password": password})
    assert response.status == 401
    assert response.json == {"error": {"code": "unauthenticated", "message": "User name or password incorrect."}}


def test_login_needs_strings(api, users):
    assert api.call("POST", f"{V1}/login", {"username": "translator"}).status == 400
    assert api.call("POST", f"{V1}/login", {"username": 1, "password": "x"}).status == 400


def test_login_rehashes_an_md5_password(api, store):
    user = store.create_user("old", "user", "md5$37b51d194a7513e45b56f6524f2d51f2")  # "bar"
    api.login("old", "bar")
    stored = store.get_user(user.id).password_hash
    assert stored.startswith("scrypt$")
    assert auth.verify_password("bar", stored) == (True, False)


def test_every_login_failure_does_a_scrypt_check(api, store, users, monkeypatch):
    store.create_user("old", "user", "md5$37b51d194a7513e45b56f6524f2d51f2")
    checked = []
    real = auth.verify_password

    def spy(pw, stored):
        checked.append(stored.split("$")[0])
        return real(pw, stored)

    monkeypatch.setattr(auth, "verify_password", spy)
    for username, password in (("nobody", "x"), ("translator", "wrong"), ("old", "wrong"), ("old", "bar")):
        checked.clear()
        api.call("POST", f"{V1}/login", {"username": username, "password": password}, token=None)
        assert "scrypt" in checked, (username, checked)


def test_a_bad_token_is_401_not_anon(api, mem):
    for headers in ({"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"}):
        response = api.call("GET", f"{V1}/memories", token=None, headers=headers)
        assert response.status == 401, headers
        assert error_of(response) == "unauthenticated"


def test_logout_revokes_the_token(api, users, mem):
    api.login("translator", USER_PW)
    assert api.call("GET", f"{V1}/memories").status == 200
    assert api.call("POST", f"{V1}/logout").status == 204
    assert api.call("GET", f"{V1}/memories").status == 401


def test_logout_without_a_token_is_401(api):
    assert api.call("POST", f"{V1}/logout").status == 401


def test_a_token_from_before_a_restart_is_401(api, app_client, users, mem):
    api.login("translator", USER_PW)
    app_client.state.tokens = auth.TokenStore(app_client.state.store)  # a restart: tokens are gone
    assert api.call("GET", f"{V1}/memories/{mem.id}").status == 401


# ---------------------------------------------------------------------------- privileges


def test_anon_403_names_the_privilege(api, mem):
    rec_id = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b"}).json["id"]
    response = api.call("DELETE", f"{V1}/memories/{mem.id}/records/{rec_id}")
    assert response.status == 403
    assert response.json["error"] == {"code": "forbidden", "message": "Not authorized for privilege rec_delete."}


@pytest.mark.parametrize("method,path,priv", [
    ("GET", "/memories", "tm_read"), ("POST", "/memories", "tm_create"), ("GET", "/memories/{m}", "tm_read"),
    ("PATCH", "/memories/{m}", "tm_update"), ("DELETE", "/memories/{m}", "tm_delete"),
    ("GET", "/memories/{m}/records", "rec_read"), ("GET", "/memories/{m}/records/1", "rec_read"),
    ("POST", "/memories/{m}/records", "rec_create"), ("PUT", "/memories/{m}/records/1", "rec_update"),
    ("DELETE", "/memories/{m}/records/1", "rec_delete"), ("POST", "/memories/{m}/search", "rec_read"),
    ("POST", "/memories/{m}/gloss", "rec_read"), ("POST", "/memories/{m}/concordance", "rec_read"),
])  # fmt: skip
def test_each_route_checks_its_privilege(api, store, mem, method, path, priv):
    privileges = auth.default_privileges()
    privileges["anon"] = {p: p != priv for p in auth.PRIVILEGES}
    store.set_setting("privileges", privileges)
    response = api.call(method, V1 + path.format(m=mem.id), {"query": "x", "min_score": 0.5, "name": "n",
                                                               "memtype": "m", "source": "s", "trans": "t"})  # fmt: skip
    assert response.status == 403
    assert priv in response.json["error"]["message"]


def test_admin_has_what_anon_lacks(api, users, mem):
    api.login("admin", ADMIN_PW)
    assert api.call("DELETE", f"{V1}/memories/{mem.id}").status == 204


def test_a_demoted_user_loses_privileges_at_once(api, store, users, mem):
    """A role change ends the user's tokens (review finding 5); after logging in again they have
    the new role's privileges."""
    admin, _ = users
    api.login("admin", ADMIN_PW)
    store.update_user(admin.id, {"role": "guest"})
    assert api.call("POST", f"{V1}/memories", {"name": "x", "memtype": "m"}).status == 401
    api.login("admin", ADMIN_PW)
    assert api.call("POST", f"{V1}/memories", {"name": "x", "memtype": "m"}).status == 403


def test_privilege_changes_apply_to_existing_tokens_at_once(api, store, users, mem):
    """Privileges belong to roles and are read per request, so tokens need not end."""
    api.login("translator", USER_PW)
    privileges = auth.default_privileges()
    privileges["user"]["tm_create"] = False
    store.set_setting("privileges", privileges)
    assert api.call("POST", f"{V1}/memories", {"name": "x", "memtype": "m"}).status == 403


# ---------------------------------------------------------------------------- memories


def test_list_memories(api, store, mem):
    add(store, mem.id, "a", "b")
    glossary = store.create_memory({"name": "Terms", "memtype": "g"})
    memories = api.call("GET", f"{V1}/memories").json["memories"]
    assert [(m["id"], m["memtype"], m["size"]) for m in memories] == [(mem.id, "m", 1), (glossary.id, "g", 0)]
    assert list(memories[0]) == ["id", "name", "memtype", "size", "creator", "created_on", "client", "notes",
                                 "source_language", "target_language", "modified_by", "modified_on"]  # fmt: skip
    assert memories[0]["created_on"].endswith("Z") and len(memories[0]["created_on"]) == 20


def test_create_memory(api, users):
    api.login("translator", USER_PW)
    response = api.call("POST", f"{V1}/memories", {"name": "New", "memtype": "g", "client": "Acme", "id": 50})
    assert response.status == 201
    body = response.json
    assert (body["name"], body["memtype"], body["client"], body["size"]) == ("New", "g", "Acme", 0)
    assert body["creator"] == "translator" and body["modified_by"] == "translator"
    assert body["id"] != 50


@pytest.mark.parametrize("body", [{"memtype": "m"}, {"name": "x"}, {"name": "x", "memtype": "q"},
                                  {"name": 5, "memtype": "m"}, {"name": "", "memtype": "m"}])  # fmt: skip
def test_create_memory_bad_fields_are_400(api, users, body):
    api.login("admin", ADMIN_PW)
    assert api.call("POST", f"{V1}/memories", body).status == 400


def test_get_memory_and_404(api, mem):
    body = api.call("GET", f"{V1}/memories/{mem.id}").json
    assert (body["id"], body["name"], body["source_language"]) == (mem.id, "Main", "Japanese")
    response = api.call("GET", f"{V1}/memories/{mem.id + 10}")
    assert response.status == 404 and error_of(response) == "not_found"


def test_patch_memory(api, users, mem):
    api.login("translator", USER_PW)
    response = api.call("PATCH", f"{V1}/memories/{mem.id}", {"notes": "hello", "client": "Acme"})
    assert response.status == 200
    body = response.json
    assert (body["notes"], body["client"], body["name"], body["modified_by"]) == ("hello", "Acme", "Main", "translator")
    assert api.call("PATCH", f"{V1}/memories/999", {"notes": "x"}).status == 404
    assert api.call("PATCH", f"{V1}/memories/{mem.id}", {"created_on": "yesterday"}).status == 400


def test_delete_memory(api, store, users, mem):
    api.login("admin", ADMIN_PW)
    assert api.call("DELETE", f"{V1}/memories/{mem.id}").status == 204
    assert store.get_memory(mem.id) is None
    assert api.call("DELETE", f"{V1}/memories/{mem.id}").status == 404


# ---------------------------------------------------------------------------- records


def test_records_page(api, store, mem):
    ids = [add(store, mem.id, f"s{i}", "t").id for i in range(7)]
    body = api.call("GET", f"{V1}/memories/{mem.id}/records?page=2&page_size=3").json
    assert (body["page"], body["page_size"], body["total"]) == (2, 3, 7)
    assert [r["id"] for r in body["records"]] == ids[3:6]
    assert list(body["records"][0]) == ["id", "memory_id", "source", "trans", "context", "created_by",
                                        "modified_by", "date_created", "last_modified", "reliability",
                                        "validated", "ref_count"]  # fmt: skip
    default = api.call("GET", f"{V1}/memories/{mem.id}/records").json
    assert (default["page"], default["page_size"], len(default["records"])) == (1, 100, 7)
    past = api.call("GET", f"{V1}/memories/{mem.id}/records?page=9&page_size=500")
    assert past.status == 200 and past.json["records"] == []


@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page_size=501", "page=x", "page=-1", "page_size=1.5"])
def test_records_page_bounds_are_400(api, mem, query):
    assert api.call("GET", f"{V1}/memories/{mem.id}/records?{query}").status == 400


def test_records_page_of_a_missing_memory_is_404(api):
    assert api.call("GET", f"{V1}/memories/9/records").status == 404


def test_get_record(api, store, mem):
    rec = add(store, mem.id, "spam", "egg", reliability=3)
    body = api.call("GET", f"{V1}/memories/{mem.id}/records/{rec.id}").json
    assert (body["source"], body["trans"], body["reliability"], body["validated"]) == ("spam", "egg", 3, False)
    other = store.create_memory({"name": "Other", "memtype": "m"})
    assert api.call("GET", f"{V1}/memories/{other.id}/records/{rec.id}").status == 404  # 2.x test_wrong_memory
    assert api.call("GET", f"{V1}/memories/{mem.id}/records/{rec.id + 1}").status == 404  # test_wrong_recid


def test_add_record_new_then_existing_key(api, store, users, mem):
    api.login("translator", USER_PW)
    first = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "spam", "trans": "egg"})
    assert first.status == 201
    assert first.json["created_by"] == "translator" and first.json["modified_by"] == "translator"
    second = api.call("POST", f"{V1}/memories/{mem.id}/records",
                      {"source": "spam", "trans": "egg", "reliability": 5, "context": "c"})  # fmt: skip
    assert second.status == 200
    assert second.json["id"] == first.json["id"]
    assert (second.json["reliability"], second.json["context"]) == (5, "c")
    assert store.memory_size(mem.id) == 1


def test_add_existing_key_keeps_the_creator(api, store, users, mem):
    rec = add(store, mem.id, "spam", "egg", created_by="ryan")
    api.login("translator", USER_PW)
    body = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "spam", "trans": "egg"}).json
    assert body["id"] == rec.id and body["created_by"] == "ryan" and body["modified_by"] == "translator"


def test_add_existing_key_without_rec_update_is_403_and_unchanged(api, store, mem):
    privileges = auth.default_privileges()
    privileges["anon"]["rec_update"] = False
    store.set_setting("privileges", privileges)
    rec = add(store, mem.id, "spam", "egg", reliability=1)
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "spam", "trans": "egg", "reliability": 9})
    assert response.status == 403
    assert "rec_update" in response.json["error"]["message"]
    assert store.get_record(mem.id, rec.id).reliability == 1
    assert api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "new", "trans": "egg"}).status == 201


def test_add_record_attributes_anon_by_ip(api, store, mem):
    store.create_user("Sam", "user", auth.hash_password("x"), ip="10.0.0.5")
    body = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b"}, remote_addr="10.0.0.5").json
    assert body["created_by"] == "Sam"
    body = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "c", "trans": "d"}, remote_addr="10.0.0.6").json
    assert body["created_by"] == "anonymous"
    body = api.call("POST", f"{V1}/memories/{mem.id}/records",
                    {"source": "e", "trans": "f", "created_by": "Thunder", "modified_by": "Mountain"}).json  # fmt: skip
    assert (body["created_by"], body["modified_by"]) == ("Thunder", "Mountain")


@pytest.mark.parametrize("body", [{"source": "", "trans": "x"}, {"source": "x", "trans": ""}, {"source": "x"},
                                  {"source": "x", "trans": "y", "reliability": 10},
                                  {"source": "x", "trans": "y", "reliability": "3"},
                                  {"source": "x", "trans": "y", "validated": "yes"},
                                  {"source": "x", "trans": "y", "date_created": "not a time"}])  # fmt: skip
def test_add_record_bad_fields_are_400(api, mem, body):
    assert api.call("POST", f"{V1}/memories/{mem.id}/records", body).status == 400


def test_add_record_to_a_missing_memory_is_404(api):
    assert api.call("POST", f"{V1}/memories/3/records", {"source": "a", "trans": "b"}).status == 404


def test_update_record(api, store, mem):
    rec = add(store, mem.id, "xxx", "yyy")
    body = api.call("PUT", f"{V1}/memories/{mem.id}/records/{rec.id}",
                    {"source": "日本語", "trans": "カタカナ", "reliability": 4, "ref_count": 3, "validated": True,
                     "created_by": "Thunder", "modified_by": "Mountain"}).json  # fmt: skip
    assert (body["source"], body["trans"], body["reliability"], body["ref_count"], body["validated"]) == (
        "日本語", "カタカナ", 4, 3, True)  # fmt: skip
    assert (body["created_by"], body["modified_by"]) == ("Thunder", "Mountain")


def test_update_missing_record_is_404_and_adds_nothing(api, store, mem):
    response = api.call("PUT", f"{V1}/memories/{mem.id}/records/5", {"source": "a", "trans": "b"})
    assert response.status == 404 and error_of(response) == "not_found"
    assert store.memory_size(mem.id) == 0
    other = store.create_memory({"name": "Other", "memtype": "m"})
    rec = add(store, mem.id, "a", "b")
    assert api.call("PUT", f"{V1}/memories/{other.id}/records/{rec.id}", {"source": "c"}).status == 404


def test_update_record_to_an_existing_key_is_409(api, store, mem):
    add(store, mem.id, "xxx", "yyy")
    second = add(store, mem.id, "spam", "eggs")
    response = api.call("PUT", f"{V1}/memories/{mem.id}/records/{second.id}", {"source": "xxx", "trans": "yyy"})
    assert response.status == 409 and error_of(response) == "conflict"
    assert store.get_record(mem.id, second.id).source == "spam"


def test_delete_record(api, users, store, mem):
    rec = add(store, mem.id, "a", "b")
    api.login("translator", USER_PW)
    assert api.call("DELETE", f"{V1}/memories/{mem.id}/records/{rec.id}").status == 204
    assert store.get_record(mem.id, rec.id) is None
    response = api.call("DELETE", f"{V1}/memories/{mem.id}/records/{rec.id}")
    assert response.status == 404 and error_of(response) == "not_found"


# ---------------------------------------------------------------------------- search


def search(api, mem, query, min_score=0.5, field="source"):
    response = api.call("POST", f"{V1}/memories/{mem.id}/search", {"query": query, "min_score": min_score, "field": field})
    assert response.status == 200, response.json
    return response.json["matches"]


def test_search_source_and_trans(api, store, mem):
    rec = add(store, mem.id, "spam", "egg")
    [hit] = search(api, mem, "spam")
    assert hit == {**api.call("GET", f"{V1}/memories/{mem.id}/records/{rec.id}").json, "score": 1.0}
    assert search(api, mem, "ham")[0]["score"] == 0.5  # 2.x test_search_ham (Felix: 2 edits of 4)
    assert search(api, mem, "zzzz") == []
    assert search(api, mem, "eggs", field="trans")[0]["source"] == "spam"  # 2.x rsearch
    assert search(api, mem, "egg", field="source") == []


def test_search_orders_by_score_then_id_and_caps_at_20(api, store, mem):
    ids = [add(store, mem.id, "aaa bbb", f"t{i}").id for i in range(22)]
    best = add(store, mem.id, "aaa bbbc", "x").id
    hits = search(api, mem, "aaa bbbc")
    assert len(hits) == 20
    assert hits[0]["id"] == best and hits[0]["score"] == 1.0
    assert [h["id"] for h in hits[1:]] == ids[:19]
    assert all(h["score"] == 0.875 for h in hits[1:])


def test_search_score_is_rounded_to_6_decimals(api, store, mem):
    add(store, mem.id, "abcdefg", "x")
    assert search(api, mem, "abcdefh", 0.5)[0]["score"] == round(6 / 7, 6)


def test_search_min_score(api, store, mem):
    for source in ("aaa bbb ccc", "aaa zzz ccc", "fugga fugga"):
        add(store, mem.id, source, "egg")
    assert search(api, mem, "aaa ccc", 0.75) == []  # 2.x test_search_75_to_0_hits
    assert len(search(api, mem, "aaa ccc", 0.5)) == 2  # 2.x test_search_50_to_2_hits


@pytest.mark.parametrize("body", [{"min_score": 0.5}, {"query": "x"}, {"query": "x", "min_score": 1.5},
                                  {"query": "x", "min_score": -0.1}, {"query": "x", "min_score": "0.5"},
                                  {"query": 5, "min_score": 0.5}, {"query": "x", "min_score": 0.5, "field": "both"}])  # fmt: skip
def test_search_bad_bodies_are_400(api, mem, body):
    assert api.call("POST", f"{V1}/memories/{mem.id}/search", body).status == 400


def test_search_of_a_missing_memory_is_404(api):
    assert api.call("POST", f"{V1}/memories/2/search", {"query": "spam", "min_score": 0.5}).status == 404


def test_search_empty_query_is_an_empty_list(api, store, mem):
    add(store, mem.id, "spam", "egg")
    assert search(api, mem, "", 0.0) == []


def test_search_sees_new_records_and_updated_values(api, store, mem):
    rec = add(store, mem.id, "xxx", "yyy")
    assert search(api, mem, "xxx")[0]["reliability"] == 0
    store.update_record(mem.id, rec.id, {"reliability": 4})  # 2.x test_reliability_then_find
    assert search(api, mem, "xxx")[0]["reliability"] == 4
    add(store, mem.id, "xxy", "z")
    assert len(search(api, mem, "xxx")) == 2


def test_search_japanese_with_normalization_on_and_off(api, store, mem):
    rec = add(store, mem.id, "本日は晴天なり", "日本語")
    assert search(api, mem, "本日晴天なり")[0]["id"] == rec.id  # 2.x test_search_japanese
    full = add(store, mem.id, "ＡＢＣのテスト", "x")
    assert search(api, mem, "abcのてすと", 1.0)[0]["id"] == full.id  # width, case and hiragana folded
    store.set_setting("normalize_width", False)
    store.set_setting("normalize_hira", False)
    assert search(api, mem, "abcのてすと", 1.0) == []
    store.set_setting("normalize_width", True)
    assert search(api, mem, "abcのテスト", 1.0)[0]["id"] == full.id
    store.set_setting("normalize_case", False)
    assert search(api, mem, "abcのテスト", 1.0) == []
    assert search(api, mem, "ABCのテスト", 1.0)[0]["id"] == full.id


def test_search_ignores_markup(api, store, mem):
    rec = add(store, mem.id, "I <b>love</b> spam", "x")
    assert search(api, mem, "I love <i>spam</i>", 1.0)[0]["id"] == rec.id


# ---------------------------------------------------------------------------- gloss


def gloss(api, mem, query, min_score):
    response = api.call("POST", f"{V1}/memories/{mem.id}/gloss", {"query": query, "min_score": min_score})
    assert response.status == 200, response.json
    return [(h["source"], h["score"]) for h in response.json["matches"]]


def test_gloss_exact(api, store, mem):
    add(store, mem.id, "xxx", "yyy")
    add(store, mem.id, "spam", "egg")
    add(store, mem.id, "分解", "separation")
    add(store, mem.id, "CMYK分解", "CMYK separation")
    assert gloss(api, mem, "I have xxx spam", 1.0) == [("spam", 1.0), ("xxx", 1.0)]  # longest first
    assert gloss(api, mem, "I have CMYK分解 movies", 1.0) == [("CMYK分解", 1.0), ("分解", 1.0)]
    assert gloss(api, mem, "I have xx movies", 1.0) == []


def test_gloss_fuzzy(api, store, mem):
    add(store, mem.id, "xxx", "yyy")
    add(store, mem.id, "xxxx", "egg")
    add(store, mem.id, "UT414", "UT414")
    assert gloss(api, mem, "aaa xx yyy", 0.5) == [("xxxx", 0.5), ("xxx", round(2 / 3, 6))]
    assert gloss(api, mem, "I have x movies", 0.5) == []  # 2.x test_simple_50_nomatch
    assert gloss(api, mem, "I have UT414 movies", 0.5) == [("UT414", 1.0)]


def test_gloss_caps_at_20_longest_first(api, store, mem):
    for i in range(25):
        add(store, mem.id, "term" + "x" * i, "t")
    hits = gloss(api, mem, "term" + "x" * 30, 1.0)
    assert [len(s) for s, _ in hits] == list(range(28, 8, -1))


def test_gloss_bad_bodies_are_400(api, mem):
    assert api.call("POST", f"{V1}/memories/{mem.id}/gloss", {"query": "x"}).status == 400
    assert api.call("POST", f"{V1}/memories/{mem.id}/gloss", {"min_score": 1}).status == 400


# ---------------------------------------------------------------------------- concordance


def concordance(api, mem, query, field="source"):
    response = api.call("POST", f"{V1}/memories/{mem.id}/concordance", {"query": query, "field": field})
    assert response.status == 200, response.json
    return response.json["records"]


def test_concordance(api, store, mem):
    rec = add(store, mem.id, "I <b>love <i>spam</i></b> in the morning!", "The parrot is deceased")
    [hit] = concordance(api, mem, "<strong>spam</strong> in")
    assert hit["id"] == rec.id and "score" not in hit
    assert concordance(api, mem, "ham") == []
    assert [r["id"] for r in concordance(api, mem, "parrot", "trans")] == [rec.id]
    assert concordance(api, mem, "parrot", "source") == []
    assert concordance(api, mem, "") == []


def test_concordance_first_20_by_id(api, store, mem):
    ids = [add(store, mem.id, f"spam {i}", "t").id for i in range(25)]
    assert [r["id"] for r in concordance(api, mem, "spam")] == ids[:20]


def test_concordance_of_a_missing_memory_is_404(api):
    assert api.call("POST", f"{V1}/memories/4/concordance", {"query": "x"}).status == 404


def test_the_api_reads_the_store_and_tokens_per_request(app_client, mem, tmp_path):
    # Step 06 replaces state.store and state.tokens at runtime (a retried import).
    from memoryserves.store import Store

    api = Api(app_client)
    assert [m["name"] for m in api.call("GET", f"{V1}/memories").json["memories"]] == ["Main"]
    other = Store.open(tmp_path / "other.db")
    try:
        other.create_memory({"name": "Imported", "memtype": "g"})
        app_client.state.store = None
        assert api.call("GET", f"{V1}/memories").status == 500
        app_client.state.store = other
        app_client.state.tokens = auth.TokenStore(other)
        assert [m["name"] for m in api.call("GET", f"{V1}/memories").json["memories"]] == ["Imported"]
    finally:
        other.close()


# ---------------------------------------------------------------------------- review round 1


def test_deeply_nested_json_is_400(api, mem):
    raw = b'{"query": ' + b"[" * 100_000 + b"]" * 100_000 + b', "min_score": 0.5}'
    response = api.call("POST", f"{V1}/memories/{mem.id}/search", raw=raw)
    assert response.status == 400 and error_of(response) == "bad_request"


def test_ref_count_beyond_64_bits_is_400(api, store, mem):
    too_big = {"source": "a", "trans": "b", "ref_count": 2**63}
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", too_big)
    assert response.status == 400 and error_of(response) == "bad_request"
    biggest = api.call("POST", f"{V1}/memories/{mem.id}/records", {**too_big, "ref_count": 2**63 - 1})
    assert biggest.status == 201 and biggest.json["ref_count"] == 2**63 - 1
    rec = biggest.json["id"]
    assert api.call("PUT", f"{V1}/memories/{mem.id}/records/{rec}", {"ref_count": 2**64}).status == 400


@pytest.mark.parametrize("content_type", ["text/plain", "text/plain; charset=utf-8",
                                          "application/x-www-form-urlencoded", "multipart/form-data; boundary=x",
                                          "application/jsonx"])  # fmt: skip
def test_a_body_that_isnt_declared_json_is_400(api, store, mem, content_type):
    # A cross-site page can POST text/plain without a CORS preflight; anon may write records.
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b"},
                        content_type=content_type)  # fmt: skip
    assert response.status == 400 and error_of(response) == "bad_request"
    assert store.memory_size(mem.id) == 0


@pytest.mark.parametrize("content_type", ["application/json", "application/json; charset=utf-8",
                                          "Application/JSON;charset=UTF-8"])  # fmt: skip
def test_json_content_types_are_accepted(api, mem, content_type):
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b"},
                        content_type=content_type)  # fmt: skip
    assert response.status == 201


def test_a_body_without_a_content_type_is_400(api, app_client, mem):
    response = app_client.request("POST", f"{V1}/memories/{mem.id}/records", json_body=b'{"source": "a", "trans": "b"}',
                                  content_type="")  # fmt: skip
    assert response.status == 400


def test_a_value_error_from_a_bug_is_500_not_echoed(api, store, mem, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise ValueError("internal detail")

    monkeypatch.setattr(store, "list_memories", broken)
    with caplog.at_level(logging.ERROR):
        response = api.call("GET", f"{V1}/memories")
    assert response.status == 500 and error_of(response) == "internal"
    assert "internal detail" not in response.text
    assert "internal detail" in caplog.text


@pytest.mark.parametrize("field", ["date_created", "last_modified"])
def test_bad_record_times_are_still_400(api, mem, field):
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b", field: "soon"})
    assert response.status == 400 and field in response.json["error"]["message"]


def test_times_with_an_offset_are_stored_as_utc(api, mem):
    body = api.call("POST", f"{V1}/memories/{mem.id}/records",
                    {"source": "a", "trans": "b", "date_created": "2026-11-30T17:00:00+09:00"}).json  # fmt: skip
    assert body["date_created"] == "2026-11-30T08:00:00Z"


def test_a_chunked_body_is_400(api, mem):
    response = api.call("POST", f"{V1}/memories/{mem.id}/search", {"query": "a", "min_score": 0.5},
                        headers={"Transfer-Encoding": "chunked"})  # fmt: skip
    assert response.status == 400
    assert "Content-Length" in response.json["error"]["message"]


@pytest.mark.parametrize("text", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"])
@pytest.mark.parametrize("field", ["date_created", "last_modified"])
def test_record_times_outside_years_1_to_9999_in_utc_are_400(api, store, mem, field, text):
    response = api.call("POST", f"{V1}/memories/{mem.id}/records", {"source": "a", "trans": "b", field: text})
    assert response.status == 400 and field in response.json["error"]["message"]
    rec = add(store, mem.id, "c", "d")
    assert api.call("PUT", f"{V1}/memories/{mem.id}/records/{rec.id}", {field: text}).status == 400


@pytest.mark.parametrize("text", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"])
@pytest.mark.parametrize("field", ["created_on", "modified_on"])
def test_memory_times_outside_years_1_to_9999_in_utc_are_400(api, users, mem, field, text):
    api.login("admin", ADMIN_PW)
    response = api.call("POST", f"{V1}/memories", {"name": "n", "memtype": "m", field: text})
    assert response.status == 400 and field in response.json["error"]["message"]
    assert api.call("PATCH", f"{V1}/memories/{mem.id}", {field: text}).status == 400
