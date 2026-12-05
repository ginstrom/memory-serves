"""The web UI root: home, help, preferences and exit (2.1.3's ``main.MemoryServesApp``).

2.x's ``backdoor`` (an unauthenticated quit) is gone. ``exit`` is POST-only (with the CSRF
token) and needs ``site_admin``.
"""

import logging

import cherrypy

from memoryserves import auth, hosts, legacy_import
from memoryserves import settings as prefs
from memoryserves.presentation import render
from memoryserves.web import context as ctx
from memoryserves.web.admin import Admin, Log, Users
from memoryserves.web.globalsearch import GlobalSearch
from memoryserves.web.repository import Glossaries, Memories
from memoryserves.web.site_records import Records

logger = logging.getLogger(__name__)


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
        # the note about anon's site_admin only while anon still has it
        anon_admin = auth.has_priv("anon", "site_admin", ctx.privileges(self.state))
        context["banner"] = legacy_import.banner(store.get_setting("legacy_import_report"), anon_site_admin=anon_admin)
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
        context["allowed_hosts"] = chr(10).join(self.state.store.get_setting(hosts.SETTING) or [])
        context["builtin_hosts"] = ", ".join(sorted({*hosts.computer_names(), hosts.normalize(self.state.host)} - {""}))
        context.update(preference_values(self.state.store))
        return render("preferences.html", context)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def editprefs(self, **kwds):
        require_post()
        store = self.state.store
        if "allowed_hosts" in kwds:  # the form always sends it; leave the setting alone otherwise
            text = kwds["allowed_hosts"] if isinstance(kwds["allowed_hosts"], str) else ""
            names, bad = hosts.parse_setting(text)
            if bad:
                ctx.feedback_error(f"Nothing was changed: {', '.join(bad)} is not a host name.")
                raise cherrypy.HTTPRedirect("/preferences", 303)
            if names != (store.get_setting(hosts.SETTING) or []):
                store.set_setting(hosts.SETTING, names)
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
