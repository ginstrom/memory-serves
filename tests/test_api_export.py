"""``GET /api/v1/memories/{id}/export`` and ``GET /api/v1/export/all.zip`` (C5, step 08)."""

import io
import json
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

import pytest

from memoryserves import auth
from memoryserves.api_v1 import IMPORT_FAILED
from memoryserves.tmx import validator
from tests.test_export import NASTY

V1 = "/api/v1"
ADMIN_PW = "admin-pass"
USER_PW = "user-pass"


@pytest.fixture
def users(store):
    store.create_user("admin", "admin", auth.hash_password(ADMIN_PW))
    store.create_user("translator", "user", auth.hash_password(USER_PW))


@pytest.fixture
def mem(store):
    memory = store.create_memory({"name": "東京 Mem", "memtype": "m", "creator": "ann",
                                  "source_language": "Japanese", "target_language": "English"})  # fmt: skip
    store.upsert_record(memory.id, {"source": "<b>犬</b> & 猫", "trans": "dog & cat", "reliability": 3})
    store.upsert_record(memory.id, {"source": "二", "trans": "two"})
    return memory


def login(client, name, password) -> str:
    response = client.request("POST", f"{V1}/login", json_body=json.dumps({"username": name, "password": password}).encode())
    assert response.status == 200
    return json.loads(response.body)["token"]


def get(client, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.request("GET", path, headers=headers)


def error(response):
    assert response.header("Content-Type").startswith("application/json")
    return json.loads(response.body)["error"]


# ---------------------------------------------------------------------------- Felix XML and TMX


def test_anon_downloads_felix_xml_with_the_default_privileges(app_client, mem):
    response = get(app_client, f"{V1}/memories/{mem.id}/export?format=felix")
    assert response.status == 200
    assert response.header("Content-Type") == "application/xml; charset=utf-8"
    quoted = urllib.parse.quote("東京_Mem.ftm")
    assert response.header("Content-Disposition").endswith(f"filename*=UTF-8''{quoted}")
    assert response.header("Content-Disposition").startswith("attachment;")
    root = ET.fromstring(response.body)
    assert root.tag == "memory" and root.findtext("head/num_records") == "2"
    assert [e.text for e in root.iter("source")] == ["<b>犬</b> & 猫", "二"]


def test_tmx_download_validates_and_has_the_memory_languages(app_client, mem):
    response = get(app_client, f"{V1}/memories/{mem.id}/export?format=tmx")
    assert response.status == 200
    assert response.header("Content-Type") == "application/xml; charset=utf-8"
    assert response.header("Content-Disposition").endswith(f"filename*=UTF-8''{urllib.parse.quote('東京_Mem.tmx')}")
    assert validator.validate_data(response.body)
    root = ET.fromstring(response.body)
    assert root.find("header").get("srclang") == "JA" and len(list(root.iter("tu"))) == 2


def test_a_glossary_downloads_as_fgloss(app_client, store):
    glossary = store.create_memory({"name": "Terms", "memtype": "g"})
    response = get(app_client, f"{V1}/memories/{glossary.id}/export?format=felix")
    assert response.header("Content-Disposition").endswith("filename*=UTF-8''Terms.fgloss")
    assert ET.fromstring(response.body).findtext("head/is_memory") == "false"


def test_a_token_works_like_anon_and_a_bad_token_is_401(app_client, mem, users):
    token = login(app_client, "translator", USER_PW)
    assert get(app_client, f"{V1}/memories/{mem.id}/export?format=felix", token).status == 200
    response = get(app_client, f"{V1}/memories/{mem.id}/export?format=felix", "nonsense")
    assert response.status == 401 and error(response)["code"] == "unauthenticated"


def test_export_needs_tm_read(app_client, store, mem):
    privileges = auth.default_privileges()
    privileges["anon"]["tm_read"] = False
    store.set_setting("privileges", privileges)
    response = get(app_client, f"{V1}/memories/{mem.id}/export?format=felix")
    assert response.status == 403
    assert error(response) == {"code": "forbidden", "message": "Not authorized for privilege tm_read."}


@pytest.mark.parametrize("fmt", ["felix", "tmx"])
def test_export_needs_rec_read_like_the_web_download(app_client, store, mem, fmt):
    """A role with ``tm_read`` but not ``rec_read`` can't read the records through an export."""
    privileges = auth.default_privileges()
    privileges["anon"]["rec_read"] = False
    store.set_setting("privileges", privileges)
    response = get(app_client, f"{V1}/memories/{mem.id}/export?format={fmt}")
    assert response.status == 403
    assert error(response) == {"code": "forbidden", "message": "Not authorized for privilege rec_read."}
    assert "犬".encode() not in response.body


@pytest.mark.parametrize("query", ["", "?format=", "?format=xls", "?format=FELIX", "?format=felix&format=tmx",
                                   "?fmt=felix"])  # fmt: skip
def test_a_missing_or_bad_format_is_400(app_client, mem, query):
    response = get(app_client, f"{V1}/memories/{mem.id}/export{query}")
    assert response.status == 400
    assert error(response)["code"] == "bad_request"
    assert "felix" in error(response)["message"] and "tmx" in error(response)["message"]


@pytest.mark.parametrize("fmt", ["felix", "tmx"])
def test_an_unknown_memory_is_404(app_client, fmt):
    response = get(app_client, f"{V1}/memories/99/export?format={fmt}")
    assert response.status == 404
    assert error(response) == {"code": "not_found", "message": "There is no memory with ID 99."}


def test_tmx_without_languages_is_409_languages_required(app_client, store):
    memory = store.create_memory({"name": "NoLang", "memtype": "m"})
    response = get(app_client, f"{V1}/memories/{memory.id}/export?format=tmx")
    assert response.status == 409
    assert error(response)["code"] == "languages_required"
    assert get(app_client, f"{V1}/memories/{memory.id}/export?format=felix").status == 200  # Felix XML needs none


def test_export_is_get_only(app_client, mem):
    response = app_client.request("POST", f"{V1}/memories/{mem.id}/export?format=felix", json_body=b"{}")
    assert response.status == 405 and error(response)["code"] == "bad_request"


def test_exports_are_not_cached(app_client, mem):
    assert get(app_client, f"{V1}/memories/{mem.id}/export?format=felix").header("Cache-Control") == "no-store"


# ---------------------------------------------------------------------------- all.zip


def test_all_zip_needs_site_admin(app_client, store, mem, users):
    for token in (None, login(app_client, "translator", USER_PW)):
        response = get(app_client, f"{V1}/export/all.zip", token)
        assert response.status == 403
        assert error(response) == {"code": "forbidden", "message": "Not authorized for privilege site_admin."}


def test_admin_downloads_every_memory_as_one_zip(app_client, store, mem, users):
    store.create_memory({"name": "Terms", "memtype": "g"})
    response = get(app_client, f"{V1}/export/all.zip", login(app_client, "admin", ADMIN_PW))
    assert response.status == 200
    assert response.header("Content-Type") == "application/zip"
    assert response.header("Content-Disposition") == (
        "attachment; filename=\"memory-serves-export.zip\"; filename*=UTF-8''memory-serves-export.zip")
    archive = zipfile.ZipFile(io.BytesIO(response.body))
    assert archive.namelist() == ["東京_Mem.ftm", "Terms.fgloss"]
    assert len(list(ET.fromstring(archive.read("東京_Mem.ftm")).iter("record"))) == 2


# ---------------------------------------------------------------------------- import-failed mode


@pytest.mark.parametrize("path", ["/memories/1/export?format=felix", "/export/all.zip"])
def test_export_endpoints_follow_import_failed_mode(app_client, path):
    app_client.state.store = None
    response = get(app_client, V1 + path)
    assert response.status == 500
    assert json.loads(response.body) == {"error": {"code": "internal", "message": IMPORT_FAILED}}


# ---------------------------------------------------------------------------- the nastiest data, end to end


def test_nasty_characters_export_as_parsable_files_through_the_api_and_the_web(app_client, store):
    memory = store.create_memory({"name": NASTY[:40], "memtype": "m", "creator": NASTY,
                                  "source_language": "Japanese", "target_language": "English"})  # fmt: skip
    store.upsert_record(memory.id, {"source": NASTY, "trans": NASTY, "context": NASTY, "created_by": NASTY,
                                    "modified_by": NASTY})  # fmt: skip
    paths = [f"{V1}/memories/{memory.id}/export?format=felix", f"{V1}/memories/{memory.id}/export?format=tmx",
             f"/memories/download/{memory.id}", f"/memories/download-tmx/{memory.id}"]  # fmt: skip
    for path in paths:
        response = get(app_client, path)
        assert response.status == 200, path
        root = ET.fromstring(response.body)  # a strict parser: well-formed
        assert root.tag in ("memory", "tmx"), path
        assert "attachment" in response.header("Content-Disposition")
        if root.tag == "tmx":
            assert validator.validate_data(response.body)
