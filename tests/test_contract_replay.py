"""Replay ``fixtures/contract/*.json`` against a fresh server seeded from ``seed.json`` (C6).

The exchanges are what felix-cat's ``FakeTransport`` serves (step 10 vendors them), so this test
is what proves the C++ client is tested against bytes the real server produces. Exchanges run in
file-name order against one server. ``"<any>"`` in an expected response matches any value; an
``Authorization: Bearer <token>`` request header gets the token ``login-ok`` returned.
"""

import json
from pathlib import Path

import pytest

from memoryserves import __version__, auth
from memoryserves.store import Store

CONTRACT = Path(__file__).resolve().parents[1] / "fixtures" / "contract"
ANY = "<any>"
TOKEN_PLACEHOLDER = "<token>"
REQUIRED = (
    "info", "login-ok", "login-bad", "memory-get", "memory-get-404", "memories-list", "records-page",
    "record-get", "record-add-new", "record-add-existing", "record-update", "record-update-404",
    "record-update-conflict", "record-delete", "record-delete-404", "search-source", "search-trans",
    "gloss-exact", "gloss-fuzzy", "concordance-source", "concordance-trans", "forbidden-delete-anon",
    "unauthenticated-bad-token", "old-api-gone",
)  # fmt: skip


def exchange_files() -> list[Path]:
    return sorted(CONTRACT.glob("[0-9][0-9]-*.json"))


def load_seed(store: Store) -> None:
    seed = json.loads((CONTRACT / "seed.json").read_text(encoding="utf-8"))
    users = [
        {"id": u["id"], "name": u["name"], "role": u["role"], "password_hash": auth.hash_password(u["password"])}
        for u in seed["users"]
    ]
    store.bulk_load(seed["memories"], seed["records"], users, seed["settings"], [])


def matches(expected, actual, where="body") -> list[str]:
    """Differences between ``expected`` (with ``"<any>"`` wildcards) and ``actual``."""
    if expected == ANY:
        return []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{where}: expected an object, got {actual!r}"]
        problems = [f"{where}: keys {sorted(expected)} != {sorted(actual)}"] if set(expected) != set(actual) else []
        for key in expected.keys() & actual.keys():
            problems += matches(expected[key], actual[key], f"{where}.{key}")
        return problems
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            return [f"{where}: expected {expected!r}, got {actual!r}"]
        problems = []
        for i, (e, a) in enumerate(zip(expected, actual, strict=True)):
            problems += matches(e, a, f"{where}[{i}]")
        return problems
    if type(expected) is not type(actual) or expected != actual:
        return [f"{where}: expected {expected!r}, got {actual!r}"]
    return []


def test_the_required_exchanges_are_all_there():
    names = [json.loads(path.read_text(encoding="utf-8"))["name"] for path in exchange_files()]
    assert len(names) == len(set(names))
    assert set(REQUIRED) <= set(names), set(REQUIRED) - set(names)
    for path in exchange_files():
        assert path.stem[3:] == json.loads(path.read_text(encoding="utf-8"))["name"], path.name


def test_step_08_added_its_error_exchanges():
    """C6's list is the minimum; 08 adds the export error cases (JSON), plus ``memory-create``, which
    makes the memory without languages that ``export-tmx-languages-required`` needs (the seed has none)."""
    names = [json.loads(path.read_text(encoding="utf-8"))["name"] for path in exchange_files()]
    assert {"memory-create", "export-unknown-format", "export-tmx-languages-required"} <= set(names)
    assert names.index("memory-create") < names.index("export-tmx-languages-required")


def test_no_two_exchanges_share_a_request():
    """felix-cat's FakeTransport picks the exchange by method, full path and body (headers are
    not compared), so two exchanges with the same request would be ambiguous there."""
    seen = {}
    for path in exchange_files():
        request = json.loads(path.read_text(encoding="utf-8"))["request"]
        key = (request["method"], request["path"], json.dumps(request["body"], sort_keys=True))
        assert key not in seen, f"{path.name} has the same request as {seen.get(key)}"
        seen[key] = path.name


ANY_ALLOWED = {"token", "date_created", "last_modified", "created_on", "modified_on"}


def wildcards(value, key=None):
    """The keys under which ``"<any>"`` appears in ``value`` (None for a list item or the root)."""
    if value == ANY:
        return [key]
    if isinstance(value, dict):
        return [k for name, item in value.items() for k in wildcards(item, name)]
    if isinstance(value, list):
        return [k for item in value for k in wildcards(item)]
    return []


def test_any_stands_only_for_tokens_and_server_set_times():
    for path in exchange_files():
        body = json.loads(path.read_text(encoding="utf-8"))["response"]["body"]
        misplaced = [key for key in wildcards(body) if key not in ANY_ALLOWED]
        assert not misplaced, f"{path.name}: \"<any>\" under {misplaced}"


def test_the_matcher_treats_any_as_a_wildcard_at_any_depth():
    assert matches({"a": [ANY, {"b": ANY}]}, {"a": [1, {"b": [2]}]}) == []
    assert matches({"a": 1}, {"a": 1, "b": 2}) != []
    assert matches({"a": 1}, {"a": True}) != []
    assert matches([1], [1, 2]) != []


def test_contract_replay(app_client):
    load_seed(app_client.state.store)
    token = None
    for path in exchange_files():
        exchange = json.loads(path.read_text(encoding="utf-8"))
        request, expected = exchange["request"], exchange["response"]
        headers = dict(request.get("headers") or {})
        if "Authorization" in headers:
            assert token is not None or TOKEN_PLACEHOLDER not in headers["Authorization"], f"{path.name}: before login-ok"
            headers["Authorization"] = headers["Authorization"].replace(TOKEN_PLACEHOLDER, token or "")
        body = request.get("body")
        data = json.dumps(body).encode("utf-8") if body is not None else b""
        response = send(app_client, request["method"], request["path"], data, headers)

        assert response.status == expected["status"], (path.name, response.text)
        assert response.header("Content-Type").startswith("application/json"), path.name
        actual = json.loads(response.body) if response.body else None
        if exchange["name"] == "info":
            # The fixtures are pinned by felix-cat, so a server release that leaves the API alone
            # leaves them alone too: they keep the version they were made with.
            expected["body"]["version"] = __version__
        problems = matches(expected["body"], actual)
        assert not problems, (path.name, problems)
        if exchange["name"] == "login-ok":
            token = actual["token"]


def send(app_client, method, path, data: bytes, headers):
    return app_client.request(method, path, headers=headers, json_body=data)


@pytest.mark.parametrize("path", exchange_files(), ids=lambda p: p.name)
def test_each_exchange_file_has_the_c6_shape(path):
    exchange = json.loads(path.read_text(encoding="utf-8"))
    assert set(exchange) == {"name", "request", "response"}
    assert set(exchange["request"]) == {"method", "path", "headers", "body"}
    assert set(exchange["response"]) == {"status", "body"}
    assert exchange["request"]["path"].startswith(("/api/", "/jsonapi/"))
