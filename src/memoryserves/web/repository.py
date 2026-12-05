"""``/memories/`` and ``/glossaries/`` (2.1.3's ``repository.py``), on the store.

Pages that change data take POST only (with the CSRF token): ``add`` (upload),
``submitcreate``, ``submitedit``, ``delete``, ``submitmerge``, ``replace_replace``,
``replace_all``. ``replace``, ``replace_find``, ``search`` and the downloads only read.
"""

import logging

import cherrypy

from memoryserves import export, search
from memoryserves.model import Memory, percent_validated, reliability_stats, utc_now
from memoryserves.presentation import format_num, render
from memoryserves.store import KeyConflict
from memoryserves.web import context as ctx
from memoryserves.web import mem_parser
from memoryserves.web.language import LANG_CODES, get_codes
from memoryserves.web.search import as_list, filter_links, querylink

logger = logging.getLogger(__name__)

DEFAULT_CODE = (("--Select Language--", "Default"),)
MEMORY_FIELDS = ("name", "creator", "client", "source_language", "target_language", "notes")


def require_post() -> None:
    if cherrypy.request.method != "POST":
        cherrypy.response.headers["Allow"] = "POST"
        raise cherrypy.HTTPError(405)


def memory_item(store, memory: Memory) -> dict:
    """A memory as the templates use it (2.x's memory dict)."""
    item = {
        "id": memory.id, "name": memory.name, "memtype": memory.memtype, "creator": memory.creator,
        "created_on": memory.created_on, "client": memory.client, "source_language": memory.source_language,
        "target_language": memory.target_language, "notes": memory.notes, "modified_by": memory.modified_by,
        "modified_on": memory.modified_on,
    }  # fmt: skip
    item["size"] = store.memory_size(memory.id)
    return item


def connection_string(state, memory_id: int) -> str:
    return f"http://{state.host}:{state.port}/api/v1/memories/{memory_id}"


class Repository:
    """Base class for ``Memories`` and ``Glossaries``."""

    memtype = "m"
    title_string = "Memories"
    type_name = "Memory"
    dirname = "memories"

    def __init__(self, state):
        self.state = state

    @property
    def store(self):
        return self.state.store

    # ------------------------------------------------------------------------ helpers

    def set_dirname(self, context: dict) -> None:
        context["dirname"] = self.dirname

    def get_memory(self, memid) -> Memory:
        """The memory of this type, or a redirect to the list with an error message."""
        memory = self.store.get_memory(ctx.to_int(memid))
        if memory is None or memory.memtype != self.memtype:
            ctx.feedback_error(f"{self.type_name} with id {memid} not found")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/", 303)
        return memory

    def page_context(self, title: str, **kwds) -> dict:
        context = ctx.init_context(self.state, title=title, **kwds)
        self.set_dirname(context)
        context["host"] = self.state.host
        context["port"] = self.state.port
        context["connection_string"] = lambda memory_id: connection_string(self.state, memory_id)
        context["format"] = format_num
        context["title_string"] = self.title_string
        context["type_name"] = self.type_name
        return context

    def stats_item(self, memory: Memory) -> dict:
        item = memory_item(self.store, memory)
        records = self.store.find_records(memory.id, lambda r: True, None)
        item["validated"] = int(percent_validated(records) * 100)
        low, high, ave = reliability_stats(records)
        item["reliability"] = {"low": low, "high": high, "ave": f"{ave:.3f}"}
        return item

    # ------------------------------------------------------------------------ pages

    @cherrypy.expose(["list_mems"])  # /list-mems: the dispatcher reads "-" as "_"
    @ctx.requires_priv("tm_read")
    def index(self):
        context = self.page_context(f"Memory Serves :: {self.title_string}")
        context["items"] = [memory_item(self.store, m) for m in self.store.list_memories() if m.memtype == self.memtype]
        return render(f"{self.dirname}/index.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_read")
    def view(self, memid):
        memory = self.get_memory(memid)
        context = self.page_context(f"Memory Serves :: {self.title_string} :: View :: {memory.name}")
        context["item"] = self.stats_item(memory)
        context["num"] = format_num(context["item"]["size"])
        return render("view.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def browse(self, memid, page="1"):
        memory = self.get_memory(memid)
        page = max(ctx.to_int(page), 1)
        context = self.page_context(" :: ".join(["Memory Serves", self.title_string, "Browse", memory.name, f"Page {page}"]))
        context["item"] = memory_item(self.store, memory)
        search.set_pagination(context, page, context["item"]["size"])
        context["records"] = self.store.list_records(memory.id, (page - 1) * search.PAGE_SIZE, search.PAGE_SIZE)
        return render("browse.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_create")
    def create(self):
        context = self.page_context(f"Memory Serves :: Create {self.title_string}")
        context["typename"] = self.type_name
        return render("create_repo.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_create")
    def submitcreate(self, **kwds):
        require_post()
        fields = {key: kwds.get(key, "") for key in MEMORY_FIELDS}
        fields["memtype"] = self.memtype
        fields["creator"] = ctx.attribution(self.state)
        fields["modified_by"] = fields["creator"]
        if not fields["name"].strip():
            ctx.feedback_error(f"Please give the {self.type_name.lower()} a name")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/create", 303)
        memory = self.store.create_memory(fields)
        ctx.log_info(self.state, f"Created {self.type_name.lower()} {memory.name}")
        ctx.feedback_success(f"Created {self.type_name.lower()} {memory.name}")
        raise cherrypy.HTTPRedirect(f"/{self.dirname}/view/{memory.id}", 303)

    @cherrypy.expose
    @ctx.requires_priv("tm_update")
    def edit(self, memid):
        memory = self.get_memory(memid)
        context = self.page_context(f"Memory Serves :: Edit {self.title_string}")
        context["item"] = memory_item(self.store, memory)
        context["typename"] = self.type_name
        return render("edit_repo.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_update")
    def submitedit(self, memid, **kwds):
        require_post()
        memory = self.get_memory(memid)
        fields = {key: kwds[key] for key in MEMORY_FIELDS if key in kwds}
        if "name" in fields and not fields["name"].strip():
            fields.pop("name")
        fields["modified_by"] = ctx.attribution(self.state)
        memory = self.store.update_memory(memory.id, fields)
        ctx.feedback_success(f"Edited {self.type_name.lower()} {memory.name}")
        raise cherrypy.HTTPRedirect(f"/{self.dirname}/view/{memory.id}", 303)

    @cherrypy.expose
    @ctx.requires_priv("tm_delete")
    def delete(self, memid):
        require_post()
        memory = self.get_memory(memid)
        self.store.delete_memory(memory.id)
        ctx.feedback_success(f"Deleted {self.type_name.lower()} {memory.name} (id: {memory.id})")
        ctx.log_info(self.state, f"Deleted {self.type_name.lower()} {memory.name}")
        raise cherrypy.HTTPRedirect(f"/{self.dirname}/", 303)

    # ------------------------------------------------------------------------ upload and merge

    def add_page(self, item=None):
        context = self.page_context(f"Memory Serves :: {self.title_string} :: Add New", item=item)
        return render(f"{self.dirname}/add.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_create")
    def add(self, memory_file=None):
        """The upload form (GET), or an uploaded Felix memory/glossary file (POST)."""
        if cherrypy.request.method != "POST":
            return self.add_page()
        if memory_file is None or not getattr(memory_file, "filename", ""):
            ctx.feedback_error("Please select a file to upload")
            return self.add_page()
        try:
            root = mem_parser.get_root(memory_file.file)
        except mem_parser.MemoryFileError as details:
            ctx.feedback_error(f"Failed to add {self.type_name.lower()}: {details}")
            return self.add_page()
        name = memory_file.filename
        head = mem_parser.get_head(root)
        fields = {
            "name": name,
            "memtype": self.memtype,
            "creator": head.get("created_by") or ctx.attribution(self.state),
            "client": head.get("client", ""),
            "source_language": head.get("source_language", ""),
            "target_language": head.get("target_language", ""),
            "notes": head.get("notes", ""),
            "modified_by": ctx.attribution(self.state),
        }
        memory = self.store.create_memory(fields)
        added, _ = self.add_records(memory.id, root)
        ctx.log_info(self.state, f"Uploaded {self.type_name.lower()} {name} ({added} records)")
        ctx.feedback_success(f"Added {self.type_name.lower()}: {name} ({added} records)",
                             (f"/{self.dirname}/view/{memory.id}", f"View {self.type_name}"))
        return self.add_page(item={"id": memory.id, "name": name, "memtype": self.memtype})

    def add_records(self, memory_id: int, root, allow_update: bool = True) -> tuple[int, int]:
        """Upsert the file's records; returns ``(new, kept)``: how many were new, and how many matched
        an existing key and were left unchanged because ``allow_update`` is false. Bad records are skipped."""
        added = kept = 0
        who = ctx.attribution(self.state)
        for record in mem_parser.get_records(root):
            fields = mem_parser.record_fields(record)
            if not fields.get("source") or not fields.get("trans"):
                continue
            fields.setdefault("created_by", who)
            fields.setdefault("modified_by", who)
            try:
                _, created = self.store.upsert_record(memory_id, fields, allow_update=allow_update)
            except KeyConflict:  # an existing key, and the user may not update records (as in the API)
                kept += 1
                continue
            added += created
        return added, kept

    @cherrypy.expose
    @ctx.requires_priv("tm_update", "rec_create")
    def merge(self, memid):
        memory = self.get_memory(memid)
        context = self.page_context(f"Memory Serves :: {self.title_string} :: Merge :: {memory.name}")
        context["item"] = self.stats_item(memory)
        context["num"] = format_num(context["item"]["size"])
        context["mem_gloss_type"] = self.type_name
        return render("merge.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_update", "rec_create")
    def submitmerge(self, memid, memory_file=None):
        require_post()
        memory = self.get_memory(memid)
        if memory_file is None or not getattr(memory_file, "filename", ""):
            ctx.feedback_error("Please select a file to upload")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/merge/{memory.id}", 303)
        try:
            root = mem_parser.get_root(memory_file.file)
        except mem_parser.MemoryFileError as details:
            ctx.feedback_error(f"Failed to merge: {details}")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/merge/{memory.id}", 303) from None
        added, kept = self.add_records(memory.id, root, allow_update=ctx.can(self.state, "rec_update"))
        ctx.feedback_info(f"Merged {added} records from '{memory_file.filename}'")
        if kept:
            ctx.feedback_info(f"{kept} record{' already in the memory was' if kept == 1 else 's already in the memory were'} "
                              "not changed: your role doesn't have the rec_update privilege.")
        raise cherrypy.HTTPRedirect(f"/{self.dirname}/view/{memory.id}", 303)

    # ------------------------------------------------------------------------ search

    @cherrypy.expose  # also /search-help: the dispatcher reads "-" as "_"
    def search_help(self):
        return render("search/help.html", ctx.init_context(self.state, title="Search Help :: Memory Serves"))

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def search(self, memid, page="1", tofind="", queryfilters=None):
        memory = self.get_memory(memid)
        page = max(ctx.to_int(page), 1)
        queryfilters = search.get_queryfilters(tofind, as_list(queryfilters))
        records = search.search_records(self.store, memory.id, queryfilters) if queryfilters else []
        if queryfilters:
            ctx.set_results_message(len(records))
        context = self.page_context(self.title_string)
        context["title"] = self.title_string
        context["item"] = memory_item(self.store, memory)
        context["queryfilters"] = filter_links(queryfilters)
        context["replacelink"] = querylink(queryfilters)
        context["search"] = tofind
        search.set_pagination(context, page, len(records))
        context["records"] = search.slice_recs(records, context) if queryfilters else []
        return render("search/search.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def searchdownload(self, memid, queryfilters=None):
        memory = self.get_memory(memid)
        queryfilters = as_list(queryfilters)
        records = search.search_records(self.store, memory.id, queryfilters)
        content = export.felix_xml_bytes(sorted(records, key=lambda r: r.id), is_memory=self.memtype == "m",
                                         creator=ctx.attribution(self.state), created_on=utc_now())
        export.download_headers(cherrypy.response.headers, search.make_xml_filename("search_results", True))
        return content

    # ------------------------------------------------------------------------ replace

    def replace_page(self, memory: Memory, queryfilters, replacefrom="", replaceto="", found=None):
        context = self.page_context(self.title_string)
        context["title"] = self.title_string
        context["item"] = memory_item(self.store, memory)
        context["queryfilters"] = filter_links(queryfilters)
        context["replacefrom"] = replacefrom
        context["replaceto"] = replaceto
        context["found"] = found.found if found else None
        context["result"] = found.result if found else None
        context["num_matches"] = found.num_matches if found else 0
        context["nth_item"] = found.found.id if found else 0
        return render("search/replace.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def replace(self, memid, queryfilters=None, **_ignored):
        memory = self.get_memory(memid)
        return self.replace_page(memory, as_list(queryfilters))

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def replace_find(self, memid, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        memory = self.get_memory(memid)
        queryfilters = as_list(queryfilters)
        found = search.replace_find(self.store, memory.id, replacefrom, replaceto, queryfilters, ctx.to_int(nth_item))
        if found is None:
            ctx.feedback_info("No more matches")
        return self.replace_page(memory, queryfilters, replacefrom, replaceto, found)

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def replace_replace(self, memid, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        require_post()
        memory = self.get_memory(memid)
        queryfilters = as_list(queryfilters)
        done = search.replace_record(self.store, memory.id, ctx.to_int(nth_item), replacefrom, replaceto)
        if done is None:
            ctx.feedback_error("No more records found with these criteria")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/replace/{memory.id}{querylink(queryfilters)}", 303)
        if done[1]:
            ctx.feedback_info("There was another record with the same information. Replaced with your changes.")
        else:
            ctx.feedback_info("Made replacement")
        found = search.replace_find(self.store, memory.id, replacefrom, replaceto, queryfilters, ctx.to_int(nth_item))
        if found is None:
            ctx.feedback_info("No more matches")
        return self.replace_page(memory, queryfilters, replacefrom, replaceto, found)

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def replace_all(self, memid, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        require_post()
        memory = self.get_memory(memid)
        queryfilters = as_list(queryfilters)
        if replaceto == "action:delete" and not ctx.can(self.state, "rec_delete"):
            ctx.feedback_error("Deleting records needs the rec_delete privilege")
            raise cherrypy.HTTPRedirect(f"/{self.dirname}/replace/{memory.id}{querylink(queryfilters)}", 303)
        count = search.replace_all(self.store, memory.id, replacefrom, replaceto, queryfilters)
        if replaceto == "action:delete":
            ctx.feedback_info(f"Deleted {count} records")
        else:
            ctx.feedback_info(f"Made {count} replacements")
        raise cherrypy.HTTPRedirect(f"/{self.dirname}/replace/{memory.id}{querylink(queryfilters)}", 303)

    # ------------------------------------------------------------------------ downloads

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def download(self, memid):
        memory = self.get_memory(memid)
        content, filename = export.felix_xml(self.store, memory.id)
        export.download_headers(cherrypy.response.headers, filename)
        return content

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def downloadall(self):
        """Every memory and glossary as one ZIP of Felix XML files (the same on /memories and /glossaries)."""
        export.download_headers(cherrypy.response.headers, export.ALL_ZIP_NAME, "application/zip")
        return export.all_zip(self.store)

    def tmx_language_page(self, memory: Memory, languages):
        context = self.page_context("Select Languages for TMX file :: Memory Serves")
        context["languages"] = languages
        context["item"] = memory_item(self.store, memory)
        context["sourcelang"] = memory.source_language
        context["translang"] = memory.target_language
        return render("download_tmx.html", context)

    def tmx_download(self, memory: Memory, src_code: str, trans_code: str) -> bytes:
        content, filename = export.tmx(self.store, memory.id, src_code, trans_code)
        export.download_headers(cherrypy.response.headers, filename)
        return content

    @cherrypy.expose  # also /download-tmx
    @ctx.requires_priv("tm_read", "rec_read")
    def download_tmx(self, memid):
        memory = self.get_memory(memid)
        src_code, trans_code = get_codes(memory.source_language, memory.target_language)
        if not src_code or not trans_code:
            return self.tmx_language_page(memory, DEFAULT_CODE + LANG_CODES)
        return self.tmx_download(memory, src_code, trans_code)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def submittmx(self, memid, source="Default", trans="Default"):
        """The TMX language form. 2.x also stored the languages in the memory; this only
        downloads (step 05 deviation: a read privilege shouldn't change the memory)."""
        memory = self.get_memory(memid)
        src_code, trans_code = get_codes(source, trans)
        if not src_code or not trans_code:
            ctx.feedback_error("Please select source and translation languages")
            return self.tmx_language_page(memory, DEFAULT_CODE + LANG_CODES)
        return self.tmx_download(memory, src_code, trans_code)


class Memories(Repository):
    memtype = "m"
    title_string = "Memories"
    type_name = "Memory"
    dirname = "memories"


class Glossaries(Repository):
    memtype = "g"
    title_string = "Glossaries"
    type_name = "Glossary"
    dirname = "glossaries"

