"""The web UI root: home, help, preferences and exit (2.1.3's ``main.MemoryServesApp``).

2.x's ``backdoor`` (an unauthenticated quit) is gone. ``exit`` is POST-only (with the CSRF
token) and needs ``site_admin``.
"""

import logging

import cherrypy

from memoryserves import settings as prefs
from memoryserves.presentation import render
from memoryserves.web import context as ctx
from memoryserves.web.admin import Admin, Log, Users
from memoryserves.web.globalsearch import GlobalSearch
from memoryserves.web.repository import Glossaries, Memories
from memoryserves.web.site_records import Records

logger = logging.getLogger(__name__)

BANNER = (
    "Imported {memories} memories, {glossaries} glossaries, {records} records and {users} users "
    "from Memory Serves 2.x on {date}. The original files were not changed."
)


def legacy_banner(report) -> str | None:
    """The C8 banner text for the ``legacy_import_report`` setting, or None."""
    if not report:
        return None
    imported = str(report.get("imported_at", ""))
    return BANNER.format(
        memories=report.get("memories", 0),
        glossaries=report.get("glossaries", 0),
        records=report.get("records", 0),
        users=report.get("users", 0),
        date=imported[:10],
    )


def preference_values(store) -> dict:
    values = {key: bool(store.get_setting(key)) for key in (*prefs.NORMALIZE_KEYS, "one_trans_per_source")}
    values["show_systray_icon"] = bool(store.get_setting("show_systray_icon", True))
    return values


def require_post() -> None:
    if cherrypy.request.method != "POST":
        cherrypy.response.headers["Allow"] = "POST"
        raise cherrypy.HTTPError(405)


class Root:
    """``/`` and the sections under it."""

    def __init__(self, state):
        self.state = state
        self.memories = Memories(state)
        self.glossaries = Glossaries(state)
        self.users = Users(state)
        self.records = Records(state)
        self.log = Log(state)
        self.admin = Admin(state)
        self.globalsearch = GlobalSearch(state)

    @cherrypy.expose
    def index(self):
        store = self.state.store
        if not store.list_users():
            raise cherrypy.HTTPRedirect("/users/welcome", 303)
        context = ctx.init_context(self.state, title="Memory Serves :: Home")
        context["connection"] = f"{self.state.host}:{self.state.port}"
        context["banner"] = legacy_banner(store.get_setting("legacy_import_report"))
        context.update(preference_values(store))
        return render("index.html", context)

    @cherrypy.expose
    def help(self):
        return render("help.html", ctx.init_context(self.state, title="Memory Serves :: Help"))

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def preferences(self):
        context = ctx.init_context(self.state, title="Memory Serves :: Preferences")
        context["connection"] = f"{self.state.host}:{self.state.port}"
        context["data_folder"] = str(self.state.data_folder)
        context.update(preference_values(self.state.store))
        return render("preferences.html", context)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def editprefs(self, **kwds):
        require_post()
        store = self.state.store
        wanted = {
            "normalize_case": bool(kwds.get("case")),
            "normalize_width": bool(kwds.get("width")),
            "normalize_hira": bool(kwds.get("hira")),
            "one_trans_per_source": bool(kwds.get("one_trans_per_source")),
            "show_systray_icon": bool(kwds.get("systray")),
        }
        for key, value in wanted.items():
            if bool(store.get_setting(key, True if key == "show_systray_icon" else None)) != value:
                # set_setting rebuilds the match cache (normalize_*) and collapses records
                # (one_trans_per_source), so neither is redone here.
                store.set_setting(key, value)
        ctx.log_info(self.state, "Changed preferences")
        ctx.feedback_success("Changed preferences")
        raise cherrypy.HTTPRedirect("/", 303)

    @cherrypy.expose
    def exit(self):
        require_post()
        context = ctx.init_context(self.state, title="Memory Serves :: Quit")
        if not context["is_admin"]:
            ctx.feedback_error("You must be an admin to exit the program.")
            raise cherrypy.HTTPRedirect("/", 303)
        ctx.log_info(self.state, "Quit from the web page")
        self.state.request_quit()
        return render("exit.html", context)
