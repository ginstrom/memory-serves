"""A user's API tokens and web sessions end when their password or role changes (review finding 5).

Covers the web user pages (an admin editing another user, a user editing themselves), the store
directly (what any other writer, such as ``memoryserves-cli reset-admin``, does) and the CLI.
"""

import json

import pytest

from memoryserves import auth, cli
from tests.conftest import AppClient

V1 = "/api/v1"
ADMIN_PW = "admin-pass"
USER_PW = "user-pass"


@pytest.fixture
def admin(store):
    return store.create_user("admin", "admin", auth.hash_password(ADMIN_PW))


@pytest.fixture
def ann(store):
    return store.create_user("ann", "user", auth.hash_password(USER_PW))


def browser(app_client) -> AppClient:
    """Another browser (its own cookies) on the same server."""
    return AppClient(app_client.state, app_client.tree)


def api_token(client, name, password) -> str:
    body = json.dumps({"username": name, "password": password}).encode()
    response = client.request("POST", f"{V1}/login", json_body=body)
    assert response.status == 200
    return json.loads(response.body)["token"]


def token_works(client, token) -> bool:
    response = client.request("GET", f"{V1}/memories", headers={"Authorization": f"Bearer {token}"})
    assert response.status in (200, 401)
    return response.status == 200


def session_works(client, user) -> bool:
    """Whether ``client``'s web session is still logged in as ``user`` (their own edit page)."""
    response = client.get(f"/users/edit/{user.id}")
    assert response.status in (200, 303)
    return response.status == 200


def logged_in(app_client, name, password) -> AppClient:
    client = browser(app_client)
    client.login(name, password)
    return client


def test_an_admin_changing_a_password_ends_that_users_tokens_and_sessions(app_client, admin, ann):
    token = api_token(app_client, "ann", USER_PW)
    anns_browser = logged_in(app_client, "ann", USER_PW)
    assert token_works(app_client, token) and session_works(anns_browser, ann)
    admins_browser = logged_in(app_client, "admin", ADMIN_PW)
    admin_token = api_token(app_client, "admin", ADMIN_PW)
    response = admins_browser.submit(f"/users/submitedit/{ann.id}", {"name": "ann", "password": "new", "confirm": "new"})
    assert response.location == f"/users/view/{ann.id}"
    assert not token_works(app_client, token)
    assert not session_works(anns_browser, ann)
    assert session_works(admins_browser, admin) and token_works(app_client, admin_token)  # the admin's own are kept
    assert token_works(app_client, api_token(app_client, "ann", "new"))


def test_an_admin_changing_a_role_ends_that_users_tokens_and_sessions(app_client, admin, ann):
    token = api_token(app_client, "ann", USER_PW)
    anns_browser = logged_in(app_client, "ann", USER_PW)
    admins_browser = logged_in(app_client, "admin", ADMIN_PW)
    admins_browser.submit(f"/users/submitedit/{ann.id}", {"name": "ann", "role": "guest"})
    assert not token_works(app_client, token)
    assert not session_works(anns_browser, ann)


def test_a_user_changing_their_own_password_ends_their_other_tokens_and_sessions(app_client, ann):
    token = api_token(app_client, "ann", USER_PW)
    other_browser = logged_in(app_client, "ann", USER_PW)
    this_browser = logged_in(app_client, "ann", USER_PW)
    response = this_browser.submit(f"/users/submitedit/{ann.id}", {"name": "ann", "password": "new", "confirm": "new"})
    assert response.location == f"/users/view/{ann.id}"
    assert not token_works(app_client, token)
    assert not session_works(other_browser, ann)
    assert session_works(this_browser, ann)  # the browser that changed it stays logged in


def test_a_rename_keeps_tokens_and_sessions(app_client, ann):
    token = api_token(app_client, "ann", USER_PW)
    this_browser = logged_in(app_client, "ann", USER_PW)
    other_browser = logged_in(app_client, "ann", USER_PW)
    this_browser.submit(f"/users/submitedit/{ann.id}", {"name": "anne"})
    assert token_works(app_client, token)
    assert session_works(other_browser, ann) and session_works(this_browser, ann)


def test_a_password_written_to_the_store_by_another_writer_ends_tokens_and_sessions(app_client, store, ann):
    token = api_token(app_client, "ann", USER_PW)
    anns_browser = logged_in(app_client, "ann", USER_PW)
    store.update_user(ann.id, {"password_hash": auth.hash_password("new")})
    assert not token_works(app_client, token)
    assert not session_works(anns_browser, ann)


def test_reset_admin_ends_the_admins_tokens_and_sessions(app_client, app_state, admin, monkeypatch):
    token = api_token(app_client, "admin", ADMIN_PW)
    admins_browser = logged_in(app_client, "admin", ADMIN_PW)
    answers = iter(["new-pass", "new-pass"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    # the running server's store file, changed by the CLI in its own Store (as a second process would)
    assert app_state.store_path.exists()
    assert cli.main(["reset-admin", "--data-folder", str(app_state.data_folder)]) == 0
    assert not token_works(app_client, token)
    assert not session_works(admins_browser, admin)
    assert token_works(app_client, api_token(app_client, "admin", "new-pass"))


def test_a_login_that_upgrades_an_old_hash_still_gets_a_working_token_and_session(app_client, store):
    import hashlib

    old = store.create_user("old", "user", "md5$" + hashlib.md5(b"pw").hexdigest())
    token = api_token(app_client, "old", "pw")  # rehashed during this login
    assert token_works(app_client, token)
    client = logged_in(app_client, "old", "pw")
    assert session_works(client, old) and token_works(app_client, token)
