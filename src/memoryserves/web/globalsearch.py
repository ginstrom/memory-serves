"""``/globalsearch/``: search and replace across every memory (2.1.3's ``globalsearch.py``).

2.x checked no privileges here. Search and download need ``tm_read`` and ``rec_read``;
replacing needs ``rec_update`` (and ``rec_delete`` for ``action:delete``). Replacing is
POST-only, with the CSRF token.
"""

import logging

import cherrypy

from memoryserves import export, search
from memoryserves.model import utc_now
from memoryserves.presentation import render
from memoryserves.web import context as ctx
from memoryserves.web.search import as_list, filter_links, query_string, querylink

logger = logging.getLogger(__name__)


def require_post() -> None:
    if cherrypy.request.method != "POST":
        cherrypy.response.headers["Allow"] = "POST"
        raise cherrypy.HTTPError(405)


class GlobalSearch:
    def __init__(self, state):
        self.state = state

    @property
    def store(self):
        return self.state.store

    def memories(self) -> dict[int, dict]:
        return {m.id: {"id": m.id, "name": m.name, "memtype": m.memtype} for m in self.store.list_memories()}

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def index(self, page="1", tofind="", queryfilters=None):
        page = max(ctx.to_int(page), 1)
        queryfilters = search.get_queryfilters(tofind, as_list(queryfilters))
        records = search.search_records(self.store, None, queryfilters) if queryfilters else []
        if queryfilters:
            ctx.set_results_message(len(records))
        context = ctx.init_context(self.state, title="Global Search :: Memory Serves")
        context["queryfilters"] = filter_links(queryfilters)
        context["replacelink"] = query_string(queryfilters)
        context["search"] = tofind
        search.set_pagination(context, page, len(records))
        context["records"] = search.slice_recs(records, context) if queryfilters else []
        context["mems"] = self.memories()
        return render("search/globalsearch.html", context)

    @cherrypy.expose  # also /search-help: the dispatcher reads "-" as "_"
    def search_help(self):
        return render("search/help.html", ctx.init_context(self.state, title="Search Help :: Memory Serves"))

    def replace_page(self, queryfilters, replacefrom="", replaceto="", found=None):
        context = ctx.init_context(self.state, title="Global Replace :: Memory Serves")
        context["queryfilters"] = filter_links(queryfilters)
        context["replacefrom"] = replacefrom
        context["replaceto"] = replaceto
        context["found"] = found.found if found else None
        context["result"] = found.result if found else None
        context["num_matches"] = found.num_matches if found else 0
        context["nth_item"] = found.found.id if found else 0
        context["mems"] = self.memories()
        return render("search/globalreplace.html", context)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def replace(self, queryfilters=None, **_ignored):
        return self.replace_page(as_list(queryfilters))

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def replace_find(self, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        queryfilters = as_list(queryfilters)
        found = search.replace_find(self.store, None, replacefrom, replaceto, queryfilters, ctx.to_int(nth_item))
        if found is None:
            ctx.feedback_info("No more matches")
        return self.replace_page(queryfilters, replacefrom, replaceto, found)

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def replace_replace(self, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        require_post()
        queryfilters = as_list(queryfilters)
        done = search.replace_record(self.store, None, ctx.to_int(nth_item), replacefrom, replaceto)
        if done is None:
            ctx.feedback_error("No more records found with these criteria")
            raise cherrypy.HTTPRedirect("/globalsearch/replace/" + querylink(queryfilters), 303)
        if done[1]:
            ctx.feedback_info("There was another record with the same information. Replaced with your changes.")
        else:
            ctx.feedback_info("Made replacement")
        found = search.replace_find(self.store, None, replacefrom, replaceto, queryfilters, ctx.to_int(nth_item))
        if found is None:
            ctx.feedback_info("No more matches")
        return self.replace_page(queryfilters, replacefrom, replaceto, found)

    @cherrypy.expose
    @ctx.requires_priv("rec_update")
    def replace_all(self, replacefrom="", replaceto="", queryfilters=None, nth_item="0"):
        require_post()
        queryfilters = as_list(queryfilters)
        if replaceto == "action:delete" and not ctx.can(self.state, "rec_delete"):
            ctx.feedback_error("Deleting records needs the rec_delete privilege")
            raise cherrypy.HTTPRedirect("/globalsearch/replace/" + querylink(queryfilters), 303)
        count = search.replace_all(self.store, None, replacefrom, replaceto, queryfilters)
        ctx.feedback_info(f"Deleted {count} records" if replaceto == "action:delete" else f"Made {count} replacements")
        raise cherrypy.HTTPRedirect("/globalsearch/replace/" + querylink(queryfilters), 303)

    @cherrypy.expose
    @ctx.requires_priv("tm_read", "rec_read")
    def download(self, queryfilters=None):
        records = search.search_records(self.store, None, as_list(queryfilters))
        content = export.felix_xml_bytes(sorted(records, key=lambda r: r.id), is_memory=True,
                                         creator=ctx.attribution(self.state), created_on=utc_now())
        export.download_headers(cherrypy.response.headers, search.make_xml_filename("search_results", True))
        return content
