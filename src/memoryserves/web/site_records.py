"""``/records/`` (2.1.3's ``site_records.py``), on the store.

``submitadd``, ``submitedit``, ``editinplace`` and ``delete`` are POST-only (with the CSRF
token). Edits are attributed with ``auth.attribute_user`` (C4).
"""

import json
import logging

import cherrypy

from memoryserves.model import Memory, Record, format_time, utc_now
from memoryserves.presentation import render, rich
from memoryserves.store import KeyConflict, NotFound
from memoryserves.web import context as ctx

logger = logging.getLogger(__name__)

EDIT_FIELDS = ("source", "trans", "context", "reliability", "validated")


def require_post() -> None:
    if cherrypy.request.method != "POST":
        cherrypy.response.headers["Allow"] = "POST"
        raise cherrypy.HTTPError(405)


def dirname(memory: Memory) -> str:
    return "memories" if memory.memtype == "m" else "glossaries"


def set_memtype(memory: Memory, context: dict) -> None:
    if memory.memtype == "m":
        context["dirname"] = "memories"
        context["memtype"] = "Memory"
    else:
        context["dirname"] = "glossaries"
        context["memtype"] = "Glossary"


def form_fields(kwds: dict) -> dict:
    """Record fields from an add/edit form. An unticked checkbox sends nothing."""
    fields = {key: kwds[key] for key in ("source", "trans", "context") if key in kwds}
    if "reliability" in kwds:
        try:
            fields["reliability"] = min(max(int(kwds["reliability"]), 0), 9)
        except (TypeError, ValueError):
            pass
    fields["validated"] = str(kwds.get("validated", "")).strip().lower() in ("on", "true", "1")
    return fields


class Records:
    def __init__(self, state):
        self.state = state

    @property
    def store(self):
        return self.state.store

    def get(self, memid, recid=None) -> tuple[Memory, Record | None]:
        memory = self.store.get_memory(ctx.to_int(memid))
        if memory is None:
            ctx.feedback_error("Memory/Glossary not found")
            raise cherrypy.HTTPRedirect("/memories/", 303)
        if recid is None:
            return memory, None
        record = self.store.get_record(memory.id, ctx.to_int(recid))
        if record is None:
            ctx.feedback_error("Record not found")
            raise cherrypy.HTTPRedirect(f"/{dirname(memory)}/view/{memory.id}", 303)
        return memory, record

    def page(self, template: str, title: str, memory: Memory, **kwds):
        context = ctx.init_context(self.state, title=title, mem_id=memory.id, mem_name=memory.name, **kwds)
        set_memtype(memory, context)
        return render(template, context)

    @cherrypy.expose
    @ctx.requires_priv("rec_read")
    def view(self, memid, recid, page="1"):
        memory, record = self.get(memid, recid)
        return self.page("records/view.html", "Memory Serves :: Records :: View", memory, record=record, page=page)

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def edit(self, memid, recid, page="1"):
        memory, record = self.get(memid, recid)
        return self.page("records/edit.html", "Memory Serves :: Records :: Edit", memory, record=record, page=page)

    @cherrypy.expose
    @ctx.requires_priv("rec_create")
    def add(self, memid):
        memory, _ = self.get(memid)
        return self.page("records/add.html", "Memory Serves :: Records :: Add", memory)

    def update(self, memory: Memory, record: Record, kwds: dict) -> Record:
        """Save an edit. As in 2.x, if another record already has the edited key, the edited
        record replaces it (``update_record_replacing``)."""
        fields = form_fields(kwds)
        fields["modified_by"] = ctx.attribution(self.state)
        fields["last_modified"] = utc_now()
        record, _replaced = self.store.update_record_replacing(memory.id, record.id, fields)
        return record

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def editinplace(self, memid, recid, **kwds):
        """The browse and search pages' in-place edit (AJAX). Answers JSON; the text fields
        come back sanitised (``*_html``) for the page to insert."""
        require_post()
        cherrypy.response.headers["Content-Type"] = "application/json"
        memory = self.store.get_memory(ctx.to_int(memid))
        record = self.store.get_record(memory.id, ctx.to_int(recid)) if memory else None
        if record is None:
            cherrypy.response.status = 404
            return json.dumps({"message": "Record not found"}).encode("utf-8")
        try:
            record = self.update(memory, record, kwds)
        except (KeyConflict, ValueError) as details:
            cherrypy.response.status = 409
            return json.dumps({"message": f"Not saved: {details}"}).encode("utf-8")
        data = {
            "id": record.id,
            "source_html": str(rich(record.source)),
            "trans_html": str(rich(record.trans)),
            "context_html": str(rich(record.context)),
            "reliability": record.reliability,
            "validated": str(record.validated),
            "date_created": format_time(record.date_created),
            "last_modified": format_time(record.last_modified),
            "created_by": record.created_by,
            "modified_by": record.modified_by,
            "message": f"Edited record with id {record.id}",
        }
        return json.dumps(data).encode("utf-8")

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def submitedit(self, memid, recid, **kwds):
        require_post()
        memory, record = self.get(memid, recid)
        try:
            self.update(memory, record, kwds)
        except ValueError as details:
            ctx.feedback_error(f"Not saved: {details}")
            raise cherrypy.HTTPRedirect(f"/records/edit/{memory.id}/{record.id}", 303) from None
        ctx.feedback_success("Edited record")
        raise cherrypy.HTTPRedirect(f"/records/view/{memory.id}/{record.id}", 303)

    @cherrypy.expose
    @ctx.requires_priv("rec_create")
    def submitadd(self, memid, **kwds):
        require_post()
        memory, _ = self.get(memid)
        fields = form_fields(kwds)
        who = ctx.attribution(self.state)
        now = utc_now()
        fields.update(created_by=who, modified_by=who, date_created=now, last_modified=now)
        if not fields.get("source") or not fields.get("trans"):
            ctx.feedback_error("A record needs a source and a translation")
            raise cherrypy.HTTPRedirect(f"/records/add/{memory.id}", 303)
        existing = self.existing(memory, fields)
        if existing is not None and not ctx.can(self.state, "rec_update"):
            ctx.feedback_error("A record with that source and translation already exists")
            raise cherrypy.HTTPRedirect(f"/records/add/{memory.id}", 303)
        try:
            if existing is not None:  # same key: update it, keeping its creation fields
                for key in ("created_by", "date_created"):
                    fields.pop(key)
                record = self.store.update_record(memory.id, existing.id, fields)
            else:
                # a record added since the check above is overwritten only with rec_update (KeyConflict otherwise)
                record, _created = self.store.upsert_record(
                    memory.id, fields, allow_update=ctx.can(self.state, "rec_update"))
        except (NotFound, KeyConflict, ValueError) as details:
            ctx.feedback_error(f"Not added: {details}")
            raise cherrypy.HTTPRedirect(f"/records/add/{memory.id}", 303) from None
        ctx.feedback_success("Added record")
        raise cherrypy.HTTPRedirect(f"/records/view/{memory.id}/{record.id}", 303)

    def existing(self, memory: Memory, fields: dict) -> Record | None:
        """The record that already has this key (C2 key rules), if any."""
        one_trans = bool(self.store.get_setting("one_trans_per_source"))
        source, trans = fields["source"], fields["trans"]
        hits = self.store.find_records(memory.id, lambda r: r.source == source and (one_trans or r.trans == trans), 1)
        return hits[0] if hits else None

    @cherrypy.expose
    @ctx.requires_priv("rec_delete")
    def delete(self, memid, recid, next="/"):
        require_post()
        next_url = ctx.safe_next(next)
        memory = self.store.get_memory(ctx.to_int(memid))
        if memory is None:
            ctx.log_warning(self.state, f"Memory with id: {memid} not found")
            ctx.feedback_error("Memory/Glossary not found")
            raise cherrypy.HTTPRedirect(next_url, 303)
        if not self.store.delete_record(memory.id, ctx.to_int(recid)):
            ctx.feedback_error("Record not found")
            raise cherrypy.HTTPRedirect(next_url, 303)
        ctx.feedback_success("Deleted record")
        raise cherrypy.HTTPRedirect(next_url.rstrip("/") or "/", 303)
