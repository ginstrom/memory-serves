"""Security behaviour of the web UI (step 05, R9): escaping, CSRF, sessions, the removed
backdoor, exit, login hashing and privilege checks. All through ``app_client``."""

import hashlib
import html
import json
import re
from pathlib import Path

import pytest

from memoryserves import auth, presentation
from tests.conftest import CSRF_FIELD

TEMPLATE_DIR = Path(__file__).parent.parent / "src" / "memoryserves" / "templates"
PASSWORD = "correct horse"


@pytest.fixture
def admin(store):
    return store.create_user("admin", "admin", auth.hash_password(PASSWORD))


@pytest.fixture
def memory(store):
    return store.create_memory({"name": "Mem", "memtype": "m", "creator": "admin"})


def add_record(store, memory, **fields):
    values = {"source": "src", "trans": "trn", "created_by": "x", "modified_by": "x"}
    values.update(fields)
    record, _ = store.upsert_record(memory.id, values)
    return record


# ---------------------------------------------------------------------------- A7: escaping

SCRIPT = "<script>alert(1)</script>"
ESCAPED = "&lt;script&gt;alert(1)&lt;/script&gt;"


def assert_rich(body: str) -> None:
    assert ESCAPED in body
    assert "<b>bold</b>" in body
    assert "<script>alert" not in body


def test_rich_text_escaping(app_client, store, admin, memory):
    record = add_record(store, memory, source=SCRIPT + "<b>bold</b>", trans=SCRIPT + "<b>bold</b>",
                        context=SCRIPT + "<b>bold</b>")
    for path in (f"/memories/browse/{memory.id}/1", f"/records/view/{memory.id}/{record.id}"):
        response = app_client.get(path)
        assert response.status == 200, path
        assert_rich(response.text)
        # source, trans and context all go through the filter
        assert response.text.count(ESCAPED) >= 3, path


def test_rich_text_removes_disallowed_attributes(app_client, store, memory):
    record = add_record(store, memory, source='<span onclick="evil()" style="color:red">x</span>',
                        trans='<a href="javascript:evil()">y</a><img src=x onerror="evil()">')
    body = app_client.get(f"/records/view/{memory.id}/{record.id}").text
    assert "onclick" not in body
    assert "javascript:" not in body
    assert "<img" not in body  # a disallowed tag shows as text
    assert '&lt;img src=x onerror="evil()"&gt;' in body
    assert '<span style="color:red">x</span>' in body


def test_memory_name_is_escaped(app_client, store):
    memory = store.create_memory({"name": SCRIPT, "memtype": "m", "creator": "admin"})
    for path in ("/memories/", f"/memories/view/{memory.id}", f"/memories/browse/{memory.id}/1"):
        body = app_client.get(path).text
        assert ESCAPED in body, path
        assert "<script>alert" not in body, path


def test_in_place_edit_returns_sanitised_html(app_client, store, admin, memory):
    record = add_record(store, memory)
    app_client.login("admin", PASSWORD)
    response = app_client.submit(f"/records/editinplace/{memory.id}/{record.id}",
                                 {"source": SCRIPT + "<b>bold</b>", "trans": "t", "context": "", "reliability": "3"})
    assert response.status == 200
    data = json.loads(response.text)
    assert data["source_html"] == ESCAPED + "<b>bold</b>"


def test_templates_use_no_unescaped_output_except_rich():
    """``| n`` turns escaping off; the only allowed use is ``| n, rich``."""
    offenders = []
    for path in TEMPLATE_DIR.rglob("*.html"):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in re.finditer(r"\$\{[^}]*\|\s*([^}]*)\}", line):
                filters = [f.strip() for f in match.group(1).split(",")]
                if "n" in filters and filters != ["n", "rich"]:
                    offenders.append(f"{path.name}:{number}: {match.group(0)}")
            if "disable_unicode" in line or "default_filters" in line:
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert offenders == []


# ---------------------------------------------------------------------------- sessions


def test_session_cookie_is_httponly_and_samesite_strict(app_client):
    response = app_client.get("/users/login/")
    cookies = [c for c in response.header_values("Set-Cookie") if c.startswith("session_id=")]
    assert cookies
    flags = [part.strip().lower() for part in cookies[0].split(";")]
    assert "httponly" in flags
    assert "samesite=strict" in flags


def test_login_starts_a_new_session(app_client, admin):
    app_client.get("/users/login/")
    before = app_client.cookies["session_id"]
    app_client.login("admin", PASSWORD)
    assert app_client.cookies["session_id"] != before


def test_pages_send_framing_and_sniffing_headers(app_client, admin):
    response = app_client.get("/help")
    assert response.header("X-Frame-Options") == "DENY"
    assert response.header("X-Content-Type-Options") == "nosniff"


# ---------------------------------------------------------------------------- backdoor and exit


def test_backdoor_is_gone(app_client, admin):
    assert app_client.get("/backdoor").status == 404
    assert app_client.post("/backdoor", {}).status in (403, 404)


def test_exit_as_non_admin_is_refused(app_client, app_state, store, admin):
    store.create_user("bob", "user", auth.hash_password(PASSWORD))
    app_client.login("bob", PASSWORD)
    response = app_client.submit("/exit")
    assert response.status == 303
    assert app_state.quit_requests == []
    assert "You must be an admin to exit the program." in app_client.get("/").text


def test_exit_as_admin_requests_quit(app_client, app_state, admin):
    app_client.login("admin", PASSWORD)
    response = app_client.submit("/exit")
    assert response.status == 200
    assert "Memory Serves Terminated" in response.text
    assert app_state.quit_requests == [True]


def test_exit_by_get_does_nothing(app_client, app_state, admin):
    app_client.login("admin", PASSWORD)
    assert app_client.get("/exit").status == 405
    assert app_state.quit_requests == []


# ---------------------------------------------------------------------------- login and hashing


def test_md5_user_is_rehashed_to_scrypt_on_login(app_client, store):
    md5 = "md5$" + hashlib.md5(PASSWORD.encode("utf-8")).hexdigest()
    user = store.create_user("old", "admin", md5)
    response = app_client.login("old", PASSWORD)
    assert response.location == "/"
    stored = store.get_user(user.id).password_hash
    assert stored.startswith("scrypt$")
    assert auth.verify_password(PASSWORD, stored) == (True, False)
    assert app_client.get("/").text.count("Log Out") >= 1


def test_wrong_password_and_unknown_user_fail_the_same_way(app_client, store, admin, monkeypatch):
    checked = []
    real_verify = auth.verify_password

    def spy(password, stored):
        checked.append(stored)
        return real_verify(password, stored)

    monkeypatch.setattr(auth, "verify_password", spy)
    messages = []
    for name, password in (("admin", "wrong"), ("nobody", PASSWORD)):
        response = app_client.submit("/users/submitlogin", {"name": name, "password": password, "next": "/"})
        assert response.status == 303
        assert response.location.startswith("/users/login/")
        page = app_client.get(response.location).text
        assert "User name or password incorrect." in page
        messages.append(CSRF_FIELD.sub("", page))
    assert messages[0] == messages[1]  # the same page, apart from the form token
    # The unknown name was still checked against a (dummy) scrypt hash, like a real user.
    assert len(checked) == 2
    assert checked[1].startswith("scrypt$")
    assert app_client.get("/").text.count("Log In") >= 1


def test_login_next_cannot_leave_the_site(app_client, admin):
    response = app_client.submit("/users/submitlogin",
                                 {"name": "admin", "password": PASSWORD, "next": "//evil.example/"})
    assert response.location == "/"


# ---------------------------------------------------------------------------- privileges


def test_anonymous_can_browse_but_not_delete_a_memory(app_client, store, admin, memory):
    add_record(store, memory)
    assert app_client.get(f"/memories/browse/{memory.id}/1").status == 200
    response = app_client.submit(f"/memories/delete/{memory.id}")
    assert response.status == 303
    assert response.location.startswith("/users/login/")
    assert store.get_memory(memory.id) is not None
    page = app_client.get(response.location).text
    assert "User role anon not authorized for privilege tm_delete" in page


def test_first_run_redirects_to_welcome(app_client):
    response = app_client.get("/")
    assert response.status == 303
    assert response.location == "/users/welcome"


def test_welcome_creates_first_admin_only_once(app_client, store):
    response = app_client.submit("/users/submitwelcome", {"name": "boss", "password": "pw", "confirm": "pw"})
    assert response.status == 303
    assert [u.name for u in store.list_users()] == ["boss"]
    assert store.list_users()[0].role == "admin"
    other = type(app_client)(app_client.state, app_client.tree)  # a second browser
    other.submit("/users/submitwelcome", {"name": "mallory", "password": "pw", "confirm": "pw"})
    assert [u.name for u in store.list_users()] == ["boss"]


def test_two_racing_first_run_submits_create_one_admin(app_client, store, monkeypatch):
    """Two browsers submit the welcome form at once: both pass the handler's "no users yet" check
    before either has created its admin. Only the first creation may succeed (review N6)."""
    other = type(app_client)(app_client.state, app_client.tree)
    other_token = other.token()
    app_client.submit("/users/submitwelcome", {"name": "boss", "password": "pw", "confirm": "pw"})
    monkeypatch.setattr(store, "list_users", list)  # the second request checked before the first committed
    response = other.post("/users/submitwelcome", {"name": "mallory", "password": "pw", "confirm": "pw",
                                                   "csrf_token": other_token})
    assert response.status == 303
    monkeypatch.undo()
    assert [u.name for u in store.list_users()] == ["boss"]
    assert other.get("/users/login/").text.count("already has an admin") == 1


def test_store_creates_the_first_user_only_while_there_are_none(store):
    from memoryserves.store import KeyConflict

    first = store.create_first_user("boss", "admin", auth.hash_password("pw"), ip="127.0.0.1")
    assert (first.name, first.role, first.ip) == ("boss", "admin", "127.0.0.1")
    with pytest.raises(KeyConflict):
        store.create_first_user("mallory", "admin", auth.hash_password("pw"))
    assert [u.name for u in store.list_users()] == ["boss"]


def test_user_cannot_change_own_role(app_client, store, admin):
    bob = store.create_user("bob", "user", auth.hash_password(PASSWORD))
    app_client.login("bob", PASSWORD)
    app_client.submit(f"/users/submitedit/{bob.id}", {"name": "bob", "role": "admin"})
    assert store.get_user(bob.id).role == "user"
    app_client.submit(f"/users/submitedit/{admin.id}", {"name": "pwned"})
    assert store.get_user(admin.id).name == "admin"


def test_user_pages_need_site_admin(app_client, store, admin):
    for path in ("/users/", "/users/add", "/users/permissions", "/log/", "/log/errorlog", "/admin/", "/preferences/"):
        response = app_client.get(path)
        assert response.status == 303, path
        assert response.location.startswith("/users/login/"), path
    assert app_client.get(f"/users/view/{admin.id}").status == 303


# ---------------------------------------------------------------------------- CSRF


@pytest.fixture
def world(store, admin, memory):
    """An admin logged-in session's targets for every state-changing form."""
    record = add_record(store, memory)
    victim = store.create_user("victim", "user", auth.hash_password(PASSWORD))
    return {"memory": memory, "record": record, "victim": victim}


def snapshot(store):
    memories = [(m.id, m.name, m.client) for m in store.list_memories()]
    records = [(r.id, r.source, r.trans, r.context) for m in store.list_memories()
               for r in store.find_records(m.id, lambda r: True, None)]
    users = [(u.id, u.name, u.role, u.password_hash) for u in store.list_users()]
    settings = {key: store.get_setting(key) for key in
                ("privileges", "normalize_case", "show_systray_icon", "one_trans_per_source")}
    return memories, records, users, settings


FELIX_XML = (b'<?xml version="1.0" encoding="UTF-8"?><memory><head><creator>x</creator></head><records>'
             b"<record><source>up</source><trans>loaded</trans></record></records></memory>")


def csrf_forms(world):
    from tests.conftest import Upload

    mem = world["memory"].id
    rec = world["record"].id
    victim = world["victim"].id
    return {
        "record add": (f"/records/submitadd/{mem}/", {"source": "new", "trans": "rec"}),
        "record edit": (f"/records/submitedit/{mem}/{rec}", {"source": "changed", "trans": "t"}),
        "record edit in place": (f"/records/editinplace/{mem}/{rec}", {"source": "changed", "trans": "t"}),
        "record delete": (f"/records/delete/{mem}/{rec}/", {"next": "/"}),
        "memory create": ("/memories/submitcreate", {"name": "Created"}),
        "memory edit": (f"/memories/submitedit/{mem}", {"name": "Renamed"}),
        "memory delete": (f"/memories/delete/{mem}", {}),
        "upload": ("/memories/add", {"memory_file": Upload("up.xml", FELIX_XML)}),
        "merge": (f"/memories/submitmerge/{mem}", {"memory_file": Upload("up.xml", FELIX_XML)}),
        "replace": (f"/memories/replace_replace/{mem}", {"replacefrom": "src", "replaceto": "zzz", "nth_item": str(rec)}),
        "replace all": (f"/memories/replace_all/{mem}", {"replacefrom": "src", "replaceto": "zzz"}),
        "global replace": ("/globalsearch/replace_replace", {"replacefrom": "src", "replaceto": "zzz", "nth_item": str(rec)}),
        "global replace all": ("/globalsearch/replace_all", {"replacefrom": "src", "replaceto": "zzz"}),
        "user add": ("/users/submitadd", {"name": "eve", "password": "p", "confirm": "p", "role": "admin"}),
        "user edit": (f"/users/submitedit/{victim}", {"name": "victim", "role": "admin", "password": "x", "confirm": "x"}),
        "user delete": (f"/users/delete/{victim}", {}),
        "permissions": ("/users/submitpermissions/", {"admin.site_admin": "on", "anon.tm_delete": "on"}),
        "preferences": ("/editprefs", {"case": "on"}),
        "clear log": ("/log/clear", {}),
    }


CSRF_CASES = [
    "record add", "record edit", "record edit in place", "record delete", "memory create", "memory edit",
    "memory delete", "upload", "merge", "replace", "replace all", "global replace", "global replace all",
    "user add", "user edit", "user delete", "permissions", "preferences", "clear log",
]


@pytest.mark.parametrize("form", CSRF_CASES)
def test_csrf_missing_or_wrong_token_is_refused(app_client, store, world, form):
    path, data = csrf_forms(world)[form]
    app_client.login("admin", PASSWORD)
    store.add_log("info", "marker")
    before = snapshot(store), len(store.list_log())
    for token in (None, "wrong-token"):
        fields = dict(data)
        if token:
            fields["csrf_token"] = token
        response = app_client.post(path, fields)
        assert response.status == 403, (form, token)
        assert snapshot(store) == before[0], (form, token)
    assert len(store.list_log()) == before[1]


@pytest.mark.parametrize("form", CSRF_CASES)
def test_csrf_page_token_is_accepted(app_client, store, world, form):
    path, data = csrf_forms(world)[form]
    app_client.login("admin", PASSWORD)
    store.add_log("info", "marker")
    before = snapshot(store)
    log_before = [e.message for e in store.list_log()]
    response = app_client.submit(path, data)
    assert response.status in (200, 303), (form, response.status)
    assert snapshot(store) != before or [e.message for e in store.list_log()] != log_before, form


@pytest.mark.parametrize("form", CSRF_CASES)
def test_get_to_mutating_url_changes_nothing(app_client, store, world, form):
    path, data = csrf_forms(world)[form]
    if form in ("upload", "merge"):
        data = {}
    app_client.login("admin", PASSWORD)
    before = snapshot(store)
    response = app_client.get(path, data)
    assert response.status in (200, 303, 405), (form, response.status)
    assert snapshot(store) == before, form


def test_exit_without_token_is_refused(app_client, app_state, admin):
    app_client.login("admin", PASSWORD)
    assert app_client.post("/exit", {}).status == 403
    assert app_client.post("/exit", {"csrf_token": "nope"}).status == 403
    assert app_state.quit_requests == []


def test_logout_needs_token(app_client, admin):
    app_client.login("admin", PASSWORD)
    assert app_client.post("/users/logout", {"next": "/"}).status == 403
    assert "Log Out" in app_client.get("/").text
    app_client.logout()
    assert "Log In" in app_client.get("/").text


# ---------------------------------------------------------------------------- review round 1


def visible(markup) -> str:
    """The text a browser shows for ``rich`` output (tags removed, entities decoded)."""
    return html.unescape(re.sub(r"<[^>]*>", "", str(markup)))


@pytest.mark.parametrize("text", ["AT&T rocks", "R&D, Q&A.", "a&b", "x & y", "&lt;b&gt;", "&amp;", "&#9733; &#x2605;"])
def test_rich_keeps_ampersands_and_entities(text):
    """Plain ``&`` stays ``&``; an entity shows as the character it names (``&lt;b&gt;`` as the
    literal text ``<b>``, never a tag)."""
    out = str(presentation.rich(text))
    assert visible(out) == html.unescape(text)
    assert "<b>" not in out


def test_rich_ampersand_on_the_record_page(app_client, store, memory):
    record = add_record(store, memory, source="AT&T rocks", trans="R&D, Q&A.")
    body = app_client.get(f"/records/view/{memory.id}/{record.id}").text
    assert "AT&amp;T rocks" in body
    assert "R&amp;D, Q&amp;A." in body
    assert "AT&T;" not in body and "R&D;" not in body


@pytest.mark.parametrize("href", ["//evil.example/", "/users/logout", "logout", "#top", "javascript:x()",
                                  "data:text/html,x", "http:/relative"])
def test_rich_link_must_be_absolute(href):
    out = str(presentation.rich(f'<a href="{href}">x</a>'))
    assert "href" not in out
    assert visible(out) == "x"


@pytest.mark.parametrize("href", ["http://example.com/a", "https://example.com/", "mailto:a@example.com"])
def test_rich_absolute_link_is_kept(href):
    assert f'href="{href}"' in str(presentation.rich(f'<a href="{href}">x</a>'))


@pytest.mark.parametrize("style", ["background:url(http://evil/t.png)", "color:red;background-image:url(//evil/t.png)",
                                   "background:URL(http://evil/t.png)", r"background:u\72l(http://evil/t.png)",
                                   "background:image-set('http://evil/t.png' 1x)"])
def test_rich_style_cannot_fetch(style):
    out = str(presentation.rich(f'<span style="{style}">x</span>'))
    assert "evil" not in out
    assert visible(out) == "x"


def test_rich_style_colours_are_kept():
    out = str(presentation.rich('<span style="color:red;background:yellow">x</span>'))
    assert "color:red" in out.replace(" ", "")
    assert "background:yellow" in out.replace(" ", "")


def test_csrf_token_in_query_string_is_refused(app_client, store, admin):
    """The token is read from the request body only: a query-string token can leak via logs or
    the Referer header."""
    app_client.login("admin", PASSWORD)
    store.add_log("info", "kept")
    response = app_client.post(f"/log/clear?csrf_token={app_client.token()}", {})
    assert response.status == 403
    assert "kept" in [e.message for e in store.list_log()]


@pytest.mark.parametrize("name, password", [("old", PASSWORD), ("old", "wrong"), ("admin", "wrong"), ("nobody", "x")])
def test_every_login_path_does_scrypt_work(app_client, store, admin, monkeypatch, name, password):
    store.create_user("old", "user", "md5$" + hashlib.md5(PASSWORD.encode("utf-8")).hexdigest())
    checked = []
    real_verify = auth.verify_password

    def spy(pw, stored):
        checked.append(stored)
        return real_verify(pw, stored)

    monkeypatch.setattr(auth, "verify_password", spy)
    app_client.submit("/users/submitlogin", {"name": name, "password": password, "next": "/"})
    assert any(s.startswith("scrypt$") for s in checked), checked
