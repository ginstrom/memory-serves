"""2.x ``site_records`` tests, ported to the web UI on the store (step 05).

The 2.x tests called ``Records`` methods with ``fake_cherrypy`` and read the rendered template
name and session messages. The port goes through ``app_client`` and checks the page, the
redirect and the store. ``TestRecordsFakeSession`` and the ``Db`` variants are merged: there is
one store now. Messages are escaped text, not HTML strings, so the tests look for the text.
2.x's in-place edit answered ``source``/``trans`` as raw text; 3.x answers ``source_html`` etc.
through the ``rich`` filter (step 05 design), and the tests check that.
"""

import json

import pytest

from memoryserves import auth
from memoryserves.model import Memory, utc_now
from memoryserves.web import site_records


@pytest.fixture
def mem(store):
    return store.create_memory({"name": "TestRecords", "memtype": "m", "creator": "x"})


@pytest.fixture
def admin_client(app_client, store):
    """Deleting records needs ``rec_delete``, which anonymous users don't have."""
    store.create_user("admin", "admin", auth.hash_password("pw"))
    app_client.login("admin", "pw")
    return app_client


def addrecords(store, mem, source, trans):
    return [store.upsert_record(mem.id, {"source": s, "trans": t})[0] for s, t in zip(source.split(), trans.split())]


def records(store, mem):
    return store.find_records(mem.id, lambda r: True, None)


class TestSetMemtype:
    def test_memory(self):
        context = {}
        site_records.set_memtype(Memory(1, "foo", "m", "", utc_now(), "", "", "", "", "", utc_now()), context)
        assert context["dirname"] == "memories", context
        assert context["memtype"] == "Memory", context

    def test_glossary(self):
        context = {}
        site_records.set_memtype(Memory(1, "foo", "g", "", utc_now(), "", "", "", "", "", utc_now()), context)
        assert context["dirname"] == "glossaries", context
        assert context["memtype"] == "Glossary", context


class TestRecords:
    def test_view(self, app_client, store, mem):
        [rec] = addrecords(store, mem, "spam", "egg")
        body = app_client.get(f"/records/view/{mem.id}/{rec.id}").text
        assert "<h1>Viewing record</h1>" in body
        assert f"/records/edit/{mem.id}/{rec.id}" in body

    def test_edit(self, app_client, store, mem):
        [rec] = addrecords(store, mem, "spam", "egg")
        body = app_client.get(f"/records/edit/{mem.id}/{rec.id}").text
        assert f'action="/records/submitedit/{mem.id}/{rec.id}"' in body
        assert ">spam</textarea>" in body

    def test_add(self, app_client, store, mem):
        body = app_client.get(f"/records/add/{mem.id}").text
        assert "Add Record to TestRecords" in body

    def test_submitadd_success(self, app_client, store, mem):
        response = app_client.submit(f"/records/submitadd/{mem.id}", {"source": "foo", "trans": "bar"})
        assert response.location.startswith(f"/records/view/{mem.id}/")
        assert "Added record" in app_client.get(response.location).text
        assert [(r.source, r.trans) for r in records(store, mem)] == [("foo", "bar")]

    def test_editinplace_record(self, app_client, store, mem):
        [rec] = addrecords(store, mem, "spam", "egg")
        data = json.loads(app_client.submit(f"/records/editinplace/{mem.id}/{rec.id}",
                                            {"source": "foo", "trans": "bar"}).text)
        assert data["source_html"] == "foo", data
        assert data["trans_html"] == "bar", data
        assert store.get_record(mem.id, rec.id).source == "foo"

    def test_editinplace_message(self, app_client, store, mem):
        [rec] = addrecords(store, mem, "spam", "egg")
        data = json.loads(app_client.submit(f"/records/editinplace/{mem.id}/{rec.id}",
                                            {"source": "foo", "trans": "bar"}).text)
        assert data["message"] == f"Edited record with id {rec.id}"

    def test_editinplace_todup_replaces_the_other_record(self, app_client, store, mem):
        rec, dup = addrecords(store, mem, "spam foo", "egg bar")
        app_client.submit(f"/records/editinplace/{mem.id}/{rec.id}", {"source": "foo", "trans": "bar"})
        assert [(r.id, r.source, r.trans) for r in records(store, mem)] == [(rec.id, "foo", "bar")]

    def test_submitedit_success(self, app_client, store, mem):
        [rec] = addrecords(store, mem, "spam", "egg")
        response = app_client.submit(f"/records/submitedit/{mem.id}/{rec.id}", {"source": "foo", "trans": "bar"})
        assert response.location == f"/records/view/{mem.id}/{rec.id}"
        assert "Edited record" in app_client.get(response.location).text

    def test_submitedit_todup(self, app_client, store, mem):
        """2.x: the edited record takes the key, and the record that had it is gone."""
        rec, dup = addrecords(store, mem, "spam foo", "egg bar")
        response = app_client.submit(f"/records/submitedit/{mem.id}/{rec.id}", {"source": "foo", "trans": "bar"})
        assert response.location == f"/records/view/{mem.id}/{rec.id}"
        assert "Edited record" in app_client.get(response.location).text
        assert [(r.id, r.source, r.trans) for r in records(store, mem)] == [(rec.id, "foo", "bar")]

    def test_submitadd_dupe(self, app_client, store, mem):
        store.set_setting("one_trans_per_source", True)
        addrecords(store, mem, "spam", "egg")
        response = app_client.submit(f"/records/submitadd/{mem.id}", {"source": "spam", "trans": "bar"})
        assert response.location.startswith(f"/records/view/{mem.id}/")
        assert [(r.source, r.trans) for r in records(store, mem)] == [("spam", "bar")]

    def test_delete_success(self, admin_client, store, mem):
        app_client = admin_client
        [rec] = addrecords(store, mem, "spam", "egg")
        response = app_client.submit(f"/records/delete/{mem.id}/{rec.id}", {"next": "/spam"})
        assert response.location == "/spam"
        assert "Deleted record" in app_client.get("/help").text

    def test_delete_success_record_gone(self, admin_client, store, mem):
        app_client = admin_client
        [rec] = addrecords(store, mem, "spam", "egg")
        app_client.submit(f"/records/delete/{mem.id}/{rec.id}", {"next": "/spam"})
        assert records(store, mem) == []

    def test_delete_memory_doesnt_exist(self, admin_client, store, mem):
        app_client = admin_client
        [rec] = addrecords(store, mem, "spam", "egg")
        response = app_client.submit(f"/records/delete/{mem.id + 1}/{rec.id}", {"next": "/spam"})
        assert response.location == "/spam"
        assert "Memory/Glossary not found" in app_client.get("/help").text
        assert len(records(store, mem)) == 1

    def test_delete_record_doesnt_exist(self, admin_client, store, mem):
        app_client = admin_client
        [rec] = addrecords(store, mem, "spam", "egg")
        response = app_client.submit(f"/records/delete/{mem.id}/{rec.id + 1}", {"next": "/spam"})
        assert response.location == "/spam"
        assert "Record not found" in app_client.get("/help").text
        assert len(records(store, mem)) == 1
