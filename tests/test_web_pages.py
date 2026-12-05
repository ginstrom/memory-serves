"""Web UI features on the store (step 05, R4): pages, attribution, preferences, connection
strings, the legacy banner, upload/download, search and replace, users and the log."""

import io
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from memoryserves import auth
from memoryserves.web import mem_parser
from tests.conftest import Upload

PASSWORD = "pw-for-tests"


@pytest.fixture
def admin(store):
    return store.create_user("admin", "admin", auth.hash_password(PASSWORD))


@pytest.fixture
def memory(store):
    return store.create_memory({"name": "Mem", "memtype": "m", "creator": "admin",
                                "source_language": "Japanese", "target_language": "English"})


@pytest.fixture
def glossary(store):
    return store.create_memory({"name": "Gloss", "memtype": "g", "creator": "admin"})


def add_record(store, memory, source="src", trans="trn", **fields):
    values = {"source": source, "trans": trans, "created_by": "x", "modified_by": "x"}
    values.update(fields)
    return store.upsert_record(memory.id, values)[0]


def records_of(store, memory):
    return store.find_records(memory.id, lambda r: True, None)


# ---------------------------------------------------------------------------- every page renders


def test_every_page_renders_for_admin(app_client, store, admin, memory, glossary):
    record = add_record(store, memory)
    add_record(store, glossary, "g1", "g2")
    app_client.login("admin", PASSWORD)
    pages = [
        "/", "/help", "/help/", "/preferences/", "/admin/", "/log/", "/log/errorlog", "/log/serverlog",
        "/users/", "/users/add", f"/users/view/{admin.id}", f"/users/edit/{admin.id}", "/users/permissions",
        "/users/login/", "/memories/", "/glossaries/", "/memories/list-mems", "/memories/create",
        "/memories/add", "/glossaries/add", f"/memories/download-tmx/{memory.id}", f"/memories/view/{memory.id}", f"/glossaries/view/{glossary.id}",
        f"/memories/browse/{memory.id}/1", f"/memories/edit/{memory.id}", f"/memories/merge/{memory.id}",
        f"/memories/search/{memory.id}", f"/memories/search/{memory.id}/1?queryfilters=src",
        f"/memories/search/{memory.id}?tofind=src", "/memories/search-help/", "/memories/search_help",
        f"/memories/replace/{memory.id}", f"/memories/replace/{memory.id}?queryfilters=src",
        f"/records/view/{memory.id}/{record.id}", f"/records/edit/{memory.id}/{record.id}",
        f"/records/add/{memory.id}", "/globalsearch/", "/globalsearch/?tofind=src", "/globalsearch/replace/",
        "/globalsearch/search-help/", "/media/style.css", "/media/memoryserves.js", "/media/copytext.js", "/favicon.ico",
    ]
    for path in pages:
        response = app_client.get(path)
        assert response.status == 200, (path, response.status, response.text[-500:])


def test_pages_reference_new_jquery_only(app_client, admin):
    body = app_client.get("/help").text
    assert "/media/js/jquery-3.7.1.min.js" in body
    assert "/media/js/jquery-ui-1.13.3.min.js" in body
    assert "1.4.2" not in body and "1.8" not in body


def test_missing_memory_is_a_redirect_not_an_error(app_client, admin):
    response = app_client.get("/memories/view/999")
    assert response.status == 303
    assert "not found" in app_client.get("/memories/").text


def test_bad_ids_are_not_found(app_client, admin):
    assert app_client.get("/memories/view/abc").status == 404
    assert app_client.get("/records/view/x/y").status == 404


# ---------------------------------------------------------------------------- attribution


def test_record_added_while_logged_in_is_attributed_to_the_user(app_client, store, memory):
    store.create_user("alice", "user", auth.hash_password(PASSWORD))
    app_client.login("alice", PASSWORD)
    response = app_client.submit(f"/records/submitadd/{memory.id}/", {"source": "a", "trans": "b"})
    assert response.status == 303
    (record,) = records_of(store, memory)
    assert record.created_by == "alice"
    assert record.modified_by == "alice"


def test_anonymous_record_from_a_users_ip_is_attributed_to_that_user(app_client, store, memory):
    store.create_user("carol", "user", auth.hash_password(PASSWORD), ip="10.1.2.3")
    app_client.remote_addr = "10.1.2.3"
    app_client.submit(f"/records/submitadd/{memory.id}/", {"source": "a", "trans": "b"})
    assert records_of(store, memory)[0].created_by == "carol"


def test_anonymous_record_is_attributed_to_anonymous(app_client, store, memory):
    store.create_user("carol", "user", auth.hash_password(PASSWORD), ip="10.1.2.3")
    app_client.remote_addr = "10.9.9.9"
    app_client.submit(f"/records/submitadd/{memory.id}/", {"source": "a", "trans": "b"})
    assert records_of(store, memory)[0].created_by == "anonymous"


def test_edit_attribution_and_fields(app_client, store, admin, memory):
    record = add_record(store, memory)
    app_client.login("admin", PASSWORD)
    app_client.submit(f"/records/submitedit/{memory.id}/{record.id}",
                      {"source": "s2", "trans": "t2", "context": "c", "reliability": "7", "validated": "true"})
    edited = store.get_record(memory.id, record.id)
    assert (edited.source, edited.trans, edited.context, edited.reliability, edited.validated) == ("s2", "t2", "c", 7, True)
    assert edited.modified_by == "admin"
    assert edited.created_by == "x"


def test_memory_create_and_edit(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    response = app_client.submit("/glossaries/submitcreate", {"name": "New", "client": "ACME"})
    created = next(m for m in store.list_memories() if m.name == "New")
    assert response.location == f"/glossaries/view/{created.id}"
    assert created.memtype == "g" and created.creator == "admin" and created.client == "ACME"
    app_client.submit(f"/glossaries/submitedit/{created.id}", {"name": "Renamed", "notes": "n"})
    assert store.get_memory(created.id).name == "Renamed"
    assert store.get_memory(created.id).notes == "n"


def test_memory_delete(app_client, store, admin, memory):
    add_record(store, memory)
    app_client.login("admin", PASSWORD)
    response = app_client.submit(f"/memories/delete/{memory.id}")
    assert response.location == "/memories/"
    assert store.get_memory(memory.id) is None


def test_record_delete_returns_to_next(app_client, store, admin, memory):
    record = add_record(store, memory)
    app_client.login("admin", PASSWORD)
    response = app_client.submit(f"/records/delete/{memory.id}/{record.id}/", {"next": f"/memories/browse/{memory.id}/1"})
    assert response.location == f"/memories/browse/{memory.id}/1"
    assert store.get_record(memory.id, record.id) is None


def test_in_place_edit_updates_the_record(app_client, store, memory):
    record = add_record(store, memory)
    response = app_client.submit(f"/records/editinplace/{memory.id}/{record.id}",
                                 {"source": "new", "trans": "t", "context": "c", "reliability": "2"})
    assert response.status == 200
    assert response.header("Content-Type").startswith("application/json")
    assert store.get_record(memory.id, record.id).source == "new"


# ---------------------------------------------------------------------------- preferences


def test_preferences_normalize_case_changes_search_results(app_client, store, admin, memory):
    add_record(store, memory, "Hello World", "x")
    app_client.login("admin", PASSWORD)
    path = f"/memories/search/{memory.id}?queryfilters=source:hello"
    assert "Hello World" in app_client.get(path).text  # normalize_case defaults on
    app_client.submit("/editprefs", {"systray": "on"})
    assert store.get_setting("normalize_case") is False
    assert "Hello World" not in app_client.get(path).text
    app_client.submit("/editprefs", {"case": "on", "systray": "on"})
    assert store.get_setting("normalize_case") is True
    assert "Hello World" in app_client.get(path).text


def test_preferences_page_shows_data_folder_read_only(app_client, app_state, admin):
    app_client.login("admin", PASSWORD)
    body = app_client.get("/preferences/").text
    assert str(app_state.data_folder) in body
    assert 'name="data_folder"' not in body


def test_preferences_show_systray_icon_defaults_on(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    assert re.search(r'name="systray" id="systray"\s+checked', app_client.get("/preferences/").text)
    app_client.submit("/editprefs", {})
    assert store.get_setting("show_systray_icon") is False


# ---------------------------------------------------------------------------- connection strings


def test_connection_strings(app_client, store, admin, memory, glossary):
    for path, item in (("/memories/", memory), ("/glossaries/", glossary), (f"/memories/view/{memory.id}", memory),
                       (f"/glossaries/view/{glossary.id}", glossary)):
        body = app_client.get(path).text
        assert f"http://127.0.0.1:8765/api/v1/memories/{item.id}" in body, path
        assert "/api/mems/" not in body, path


# ---------------------------------------------------------------------------- legacy banner (C8)

REPORT = {"source": "data.pk", "memories": 2, "glossaries": 1, "records": 10, "users": 3,
          "imported_at": "2026-12-01T00:00:00Z"}
BANNER = ("Imported 2 memories, 1 glossaries, 10 records and 3 users from Memory Serves 2.x on 2026-12-01. "
          "The original files were not changed.")


def test_legacy_banner_with_report(app_client, store, admin):
    store.set_setting("legacy_import_report", REPORT)
    assert BANNER in app_client.get("/").text


def test_no_legacy_banner_without_report(app_client, admin):
    body = app_client.get("/").text
    assert "legacy-banner" not in body
    assert "from Memory Serves 2.x" not in body


# ---------------------------------------------------------------------------- upload and download

FELIX_MEMORY = b"""<?xml version="1.0" encoding="UTF-8"?>
<memory>
  <head><creator>Ryan</creator><created_on>2009/01/02 03:04:05</created_on>
  <source_language>Japanese</source_language><target_language>English</target_language>
  <client>ACME</client></head>
  <records>
    <record><source><![CDATA[<b>one</b>]]></source><trans>uno</trans><context>c1</context>
      <reliability>3</reliability><validated>true</validated><ref_count>2</ref_count>
      <creator>Ryan</creator><modified_by>Bob</modified_by></record>
    <record><source>two</source><trans>dos</trans></record>
  </records>
</memory>"""


def test_upload_creates_memory_with_records(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    response = app_client.post("/memories/add", {"memory_file": Upload("upload.ftm", FELIX_MEMORY),
                                                 "csrf_token": app_client.token()})
    assert response.status == 200
    (memory,) = store.list_memories()
    assert (memory.name, memory.memtype, memory.client, memory.source_language) == ("upload.ftm", "m", "ACME", "Japanese")
    records = sorted(records_of(store, memory), key=lambda r: r.trans)
    assert [(r.source, r.trans) for r in records] == [("two", "dos"), ("<b>one</b>", "uno")]
    one = records[1]
    assert (one.context, one.reliability, one.validated, one.ref_count, one.created_by) == ("c1", 3, True, 2, "Ryan")
    assert "Added memory: upload.ftm (2 records)" in response.text


def test_upload_of_a_bad_file_shows_an_error(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    response = app_client.post("/glossaries/add", {"memory_file": Upload("bad.xml", b"not xml <"),
                                                   "csrf_token": app_client.token()})
    assert response.status == 200
    assert "Failed to add glossary" in response.text
    assert store.list_memories() == []


def test_merge_adds_records(app_client, store, admin, memory):
    add_record(store, memory, "two", "dos")
    app_client.login("admin", PASSWORD)
    response = app_client.post(f"/memories/submitmerge/{memory.id}",
                               {"memory_file": Upload("more.ftm", FELIX_MEMORY), "csrf_token": app_client.token()})
    assert response.location == f"/memories/view/{memory.id}"
    assert len(records_of(store, memory)) == 2
    assert "Merged 1 records from" in app_client.get(response.location).text


def merge_as_user(app_client, store, memory, rec_update: bool):
    """Merge ``FELIX_MEMORY`` as a ``user`` whose role has ``tm_update`` and ``rec_create``, and
    ``rec_update`` only if asked. The memory already holds ``two``/``dos`` with context ``keep``."""
    privileges = auth.default_privileges()
    privileges["user"]["rec_update"] = rec_update
    store.set_setting("privileges", privileges)
    store.create_user("ed", "user", auth.hash_password(PASSWORD))
    add_record(store, memory, "two", "dos", context="keep", reliability=7)
    app_client.login("ed", PASSWORD)
    response = app_client.post(f"/memories/submitmerge/{memory.id}",
                               {"memory_file": Upload("more.ftm", FELIX_MEMORY), "csrf_token": app_client.token()})
    assert response.location == f"/memories/view/{memory.id}"
    by_source = {r.source: r for r in records_of(store, memory)}
    assert set(by_source) == {"<b>one</b>", "two"}  # the new record is added either way
    return by_source["two"], app_client.get(response.location).text


def test_merge_without_rec_update_leaves_existing_records_alone(app_client, store, memory):
    two, page = merge_as_user(app_client, store, memory, rec_update=False)
    assert (two.context, two.reliability, two.modified_by) == ("keep", 7, "x")
    assert "Merged 1 records from" in page
    assert "1 record already in the memory was not changed" in page


def test_merge_with_rec_update_overwrites_existing_records(app_client, store, memory):
    two, page = merge_as_user(app_client, store, memory, rec_update=True)
    assert (two.context, two.reliability, two.modified_by) == ("keep", 7, "ed")  # the file sets no context
    assert "Merged 1 records from" in page and "not changed" not in page


def test_download_felix_xml_round_trips(app_client, store, admin, memory):
    add_record(store, memory, "<b>a</b> & ]]> b", "x", context="ctx", reliability=4, validated=True)
    response = app_client.get(f"/memories/download/{memory.id}")
    assert response.status == 200
    assert "Mem.ftm" in response.header("Content-Disposition")
    root = ET.fromstring(response.body)
    (record,) = list(mem_parser.get_records(root))
    fields = mem_parser.record_fields(record)
    assert (fields["source"], fields["trans"], fields["context"]) == ("<b>a</b> & ]]> b", "x", "ctx")
    assert fields["reliability"] == 4 and fields["validated"] is True


def test_download_glossary_extension(app_client, store, glossary):
    response = app_client.get(f"/glossaries/download/{glossary.id}")
    assert "Gloss.fgloss" in response.header("Content-Disposition")


def test_download_tmx_with_known_languages(app_client, store, memory):
    add_record(store, memory, "<b>hi</b>", "yo")
    response = app_client.get(f"/memories/download-tmx/{memory.id}")
    assert response.status == 200
    assert ".tmx" in response.header("Content-Disposition")
    root = ET.fromstring(response.body)
    segs = [(tuv.get("{http://www.w3.org/XML/1998/namespace}lang"), tuv.findtext("seg"))
            for tuv in root.iter("tuv")]
    assert segs == [("JA", "hi"), ("EN-US", "yo")] or [s for _, s in segs] == ["hi", "yo"]


def test_download_tmx_asks_for_unknown_languages(app_client, store, glossary):
    response = app_client.get(f"/glossaries/download_tmx/{glossary.id}")
    assert response.status == 200
    assert 'action="/glossaries/submittmx/' in response.text
    response = app_client.get(f"/glossaries/submittmx/{glossary.id}", {"source": "EN-US", "trans": "JA"})
    assert ".tmx" in response.header("Content-Disposition")
    assert store.get_memory(glossary.id).source_language == ""  # downloading doesn't edit the glossary


def link_hrefs(html):
    return re.findall(r'href="([^"]+)"', html)


def test_the_view_page_download_links_download(app_client, store, admin, memory):
    add_record(store, memory, "<b>a</b>", "x")
    app_client.login("admin", PASSWORD)
    links = [h for h in link_hrefs(app_client.get(f"/memories/view/{memory.id}").text) if "download" in h]
    assert links == [f"/memories/download/{memory.id}", f"/memories/download-tmx/{memory.id}"]
    felix = app_client.get(links[0])
    assert felix.header("Content-Type") == "application/xml; charset=utf-8"
    assert felix.header("Content-Disposition").startswith('attachment; filename="Mem.ftm"')
    assert len(list(ET.fromstring(felix.body).iter("record"))) == 1
    assert app_client.get(links[1]).header("Content-Disposition").startswith('attachment; filename="Mem.tmx"')


def test_the_admin_sees_a_download_everything_zip_link_that_works(app_client, store, admin, memory, glossary):
    add_record(store, memory, "a", "b")
    app_client.login("admin", PASSWORD)
    for page in ("/memories/", "/glossaries/"):
        assert page + "downloadall" in link_hrefs(app_client.get(page).text)
        assert "Download everything (ZIP)" in app_client.get(page).text
    response = app_client.get("/memories/downloadall")
    assert response.status == 200
    assert response.header("Content-Type") == "application/zip"
    assert "memory-serves-export.zip" in response.header("Content-Disposition")
    assert zipfile.ZipFile(io.BytesIO(response.body)).namelist() == ["Mem.ftm", "Gloss.fgloss"]


def test_a_non_admin_has_no_zip_link_and_cannot_download_it(app_client, store, admin, memory):
    store.create_user("ann", "user", auth.hash_password(PASSWORD))
    app_client.login("ann", PASSWORD)
    assert "downloadall" not in app_client.get("/memories/").text
    response = app_client.get("/memories/downloadall")
    assert response.status == 303 and response.location.startswith("/users/login")  # like any missing privilege
    app_client.logout()
    assert app_client.get("/glossaries/downloadall").status == 303  # anon too


def test_felix_xml_of_a_missing_memory_redirects_with_an_error(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    assert app_client.get("/memories/download/99").location == "/memories/"


# ---------------------------------------------------------------------------- search and replace


def test_search_refine_and_remove_filters(app_client, store, memory):
    add_record(store, memory, "apple pie", "x")
    add_record(store, memory, "apple tart", "y")
    body = app_client.get(f"/memories/search/{memory.id}", {"tofind": "apple"}).text
    assert "apple pie" in body and "apple tart" in body
    assert "Found 2 matches" in body
    body = app_client.get(f"/memories/search/{memory.id}", {"tofind": "pie", "queryfilters": "apple"}).text
    assert "apple pie" in body and "apple tart" not in body
    assert f'href="/memories/search/{memory.id}/?queryfilters=apple">Remove' in body


def test_search_download(app_client, store, memory):
    add_record(store, memory, "apple", "x")
    add_record(store, memory, "pear", "y")
    response = app_client.get(f"/memories/searchdownload/{memory.id}/?queryfilters=apple")
    sources = [mem_parser.record_fields(r)["source"] for r in mem_parser.get_records(ET.fromstring(response.body))]
    assert sources == ["apple"]


def test_replace_find_replace_and_all(app_client, store, admin, memory):
    a = add_record(store, memory, "aaa one", "x")
    add_record(store, memory, "aaa two", "y")
    app_client.login("admin", PASSWORD)
    body = app_client.submit(f"/memories/replace_find/{memory.id}", {"replacefrom": "aaa", "replaceto": "bbb"}).text
    assert "Will Become" in body and "bbb one" in body
    app_client.submit(f"/memories/replace_replace/{memory.id}",
                      {"replacefrom": "aaa", "replaceto": "bbb", "nth_item": str(a.id)})
    assert store.get_record(memory.id, a.id).source == "bbb one"
    response = app_client.submit(f"/memories/replace_all/{memory.id}", {"replacefrom": "aaa", "replaceto": "ccc"})
    assert response.status == 303
    assert sorted(r.source for r in records_of(store, memory)) == ["bbb one", "ccc two"]


def test_replace_delete_needs_record_delete(app_client, store, memory):
    add_record(store, memory, "aaa", "x")
    response = app_client.submit(f"/memories/replace_all/{memory.id}", {"replacefrom": "aaa", "replaceto": "action:delete"})
    assert response.status == 303  # anon has rec_update (2.x default) but not rec_delete
    assert len(records_of(store, memory)) == 1


def test_global_search_and_replace(app_client, store, admin, memory, glossary):
    add_record(store, memory, "zebra m", "x")
    add_record(store, glossary, "zebra g", "y")
    body = app_client.get("/globalsearch/", {"tofind": "zebra"}).text
    assert "zebra m" in body and "zebra g" in body
    assert f'/glossaries/view/{glossary.id}/">Gloss</a>' in body
    app_client.login("admin", PASSWORD)
    app_client.submit("/globalsearch/replace_all", {"replacefrom": "zebra", "replaceto": "horse"})
    assert [r.source for r in records_of(store, memory)] == ["horse m"]
    assert [r.source for r in records_of(store, glossary)] == ["horse g"]
    response = app_client.get("/globalsearch/download?queryfilters=horse")
    assert len(list(mem_parser.get_records(ET.fromstring(response.body)))) == 2


def test_search_needs_read_privileges(app_client, store, admin, memory):
    privs = auth.default_privileges()
    privs["anon"]["rec_read"] = False
    store.set_setting("privileges", privs)
    for path in (f"/memories/search/{memory.id}", "/globalsearch/", f"/memories/browse/{memory.id}/1"):
        response = app_client.get(path)
        assert response.location.startswith("/users/login/"), path


# ---------------------------------------------------------------------------- users, permissions, log


def test_admin_adds_edits_and_deletes_a_user(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    app_client.submit("/users/submitadd", {"name": "dave", "password": "p1", "confirm": "p1", "role": "guest"})
    dave = store.get_user_by_name("dave")
    assert dave.role == "guest" and auth.verify_password("p1", dave.password_hash)[0]
    app_client.submit(f"/users/submitedit/{dave.id}", {"name": "david", "role": "user", "password": "p2", "confirm": "p2"})
    david = store.get_user(dave.id)
    assert (david.name, david.role) == ("david", "user")
    assert auth.verify_password("p2", david.password_hash)[0]
    app_client.submit(f"/users/delete/{dave.id}")
    assert store.get_user(dave.id) is None


def test_mismatched_passwords_are_refused(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    app_client.submit("/users/submitadd", {"name": "dave", "password": "p1", "confirm": "p2"})
    assert store.get_user_by_name("dave") is None


def test_user_edits_own_password(app_client, store, admin):
    bob = store.create_user("bob", "user", auth.hash_password(PASSWORD))
    app_client.login("bob", PASSWORD)
    body = app_client.get(f"/users/edit/{bob.id}").text
    assert 'name="role"' not in body
    app_client.submit(f"/users/submitedit/{bob.id}", {"name": "bob", "password": "new", "confirm": "new"})
    assert auth.verify_password("new", store.get_user(bob.id).password_hash)[0]


def test_permissions_are_saved_and_admin_keeps_site_admin(app_client, store, admin):
    app_client.login("admin", PASSWORD)
    app_client.submit("/users/submitpermissions/", {"anon.tm_read": "on", "user.tm_delete": "on"})
    privs = store.get_setting("privileges")
    assert privs["anon"]["tm_read"] and privs["user"]["tm_delete"]
    assert not privs["anon"]["rec_read"]
    assert privs["admin"]["site_admin"]


def test_log_page_and_clear(app_client, store, admin):
    store.add_log("info", "<i>logged</i> thing", "someone")
    app_client.login("admin", PASSWORD)
    body = app_client.get("/log/").text
    assert "&lt;i&gt;logged&lt;/i&gt; thing" in body
    app_client.submit("/log/clear")
    assert store.list_log() == []


def test_server_log_page_shows_the_log_file(app_client, app_state, admin, tmp_path):
    log_file = tmp_path / "memoryserves.log"
    log_file.write_text("line one <b>\n", encoding="utf-8")
    app_state.log_file = log_file
    app_client.login("admin", PASSWORD)
    assert "line one &lt;b&gt;" in app_client.get("/log/errorlog").text
    assert "line one &lt;b&gt;" in app_client.get("/log/serverlog").text


def test_logout(app_client, admin):
    app_client.login("admin", PASSWORD)
    response = app_client.logout()
    assert response.location == "/"
    assert "You have been logged out." in app_client.get("/").text


# ---------------------------------------------------------------------------- anon with site_admin (review finding 2)

ANON_ADMIN_BANNER = 'id="anon-admin-warning"'


def give_anon_site_admin(store):
    privileges = auth.default_privileges()
    privileges["anon"]["site_admin"] = True
    store.set_setting("privileges", privileges)


@pytest.mark.parametrize("path", ["/", "/memories/", "/admin/", "/users/permissions", "/help"])
def test_admins_see_a_warning_on_every_page_while_anon_has_site_admin(app_client, store, admin, path):
    give_anon_site_admin(store)
    app_client.login("admin", PASSWORD)
    page = app_client.get(path)
    assert page.status == 200, path
    assert ANON_ADMIN_BANNER in page.text, path
    warning = page.text.split(ANON_ADMIN_BANNER, 1)[1].split("</div>", 1)[0]
    assert "anyone who can reach this server" in warning
    assert 'href="/users/permissions"' in warning


def test_an_anonymous_visitor_sees_the_warning_too(app_client, store, admin):
    give_anon_site_admin(store)
    assert ANON_ADMIN_BANNER in app_client.get("/memories/").text


@pytest.mark.parametrize("path", ["/", "/memories/", "/users/permissions"])
def test_no_warning_while_anon_is_not_an_admin(app_client, store, admin, path):
    app_client.login("admin", PASSWORD)
    assert ANON_ADMIN_BANNER not in app_client.get(path).text


def test_no_warning_for_a_user_without_site_admin(app_client, store, admin):
    privileges = auth.default_privileges()
    privileges["anon"]["site_admin"] = True
    privileges["user"]["site_admin"] = False
    store.set_setting("privileges", privileges)
    store.create_user("ed", "user", auth.hash_password(PASSWORD))
    app_client.login("ed", PASSWORD)
    assert ANON_ADMIN_BANNER not in app_client.get("/memories/").text


def test_the_warning_goes_once_the_permissions_are_fixed(app_client, store, admin):
    give_anon_site_admin(store)
    app_client.login("admin", PASSWORD)
    fields = {f"{role}.{priv}": "on" for role, privs in auth.default_privileges().items() for priv, on in privs.items() if on}
    response = app_client.submit("/users/submitpermissions", fields)
    assert response.status == 303
    assert store.get_setting("privileges")["anon"]["site_admin"] is False
    assert ANON_ADMIN_BANNER not in app_client.get("/memories/").text


def test_the_home_page_import_note_follows_the_current_permissions(app_client, store, admin):
    """The import report remembers that 2.x gave anon site_admin; the home page shows the note only
    while that is still so (review follow-up 1)."""
    store.set_setting("legacy_import_report", {"source": "data.pk", "memories": 1, "glossaries": 0, "records": 2,
                                               "users": 1, "imported_at": "2026-12-01T00:00:00Z",
                                               "anon_site_admin": True})  # fmt: skip
    give_anon_site_admin(store)
    banner = app_client.get("/").text.split('id="legacy-banner">', 1)[1].split("</div>", 1)[0]
    assert "Imported 1 memories" in banner and "anon role" in banner
    store.set_setting("privileges", auth.default_privileges())
    banner = app_client.get("/").text.split('id="legacy-banner">', 1)[1].split("</div>", 1)[0]
    assert "Imported 1 memories" in banner and "anon role" not in banner


def test_adding_a_record_without_rec_update_never_overwrites_a_racing_insert(app_client, store, memory, monkeypatch):
    """The page's "already exists" check and the write are separate; a record added in between must not be
    overwritten by a caller without rec_update (review follow-up 3)."""
    from memoryserves.web import site_records

    privileges = auth.default_privileges()
    privileges["anon"]["rec_update"] = False
    store.set_setting("privileges", privileges)
    add_record(store, memory, "a", "b", context="theirs")
    monkeypatch.setattr(site_records.Records, "existing", lambda self, memory, fields: None)  # checked before it existed
    response = app_client.submit(f"/records/submitadd/{memory.id}/", {"source": "a", "trans": "b", "context": "mine"})
    assert response.location == f"/records/add/{memory.id}"
    (record,) = records_of(store, memory)
    assert record.context == "theirs"
