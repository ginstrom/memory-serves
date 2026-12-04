"""``/admin/``, ``/users/`` and ``/log/`` (2.1.3's ``admin.py``), on the store and ``auth``.

Changes from 2.x:

- Passwords go through ``auth.verify_password``/``hash_password``. A login with an old hash
  (``md5$``, or old scrypt parameters) stores a new hash before the session starts.
- A login for an unknown user name still checks the password, against a dummy hash, and both
  failures show the same message, so neither the page nor its timing tells whether a name exists.
- The welcome page creates the first admin only while there are no users.
- A user who isn't ``site_admin`` can edit only their own name and password, not their role.
- Delete, log out and clear log are POST forms; the log pages need ``site_admin``.
"""

import logging
import secrets

import cherrypy

from memoryserves import app, auth
from memoryserves.legacy_import import LegacyImportError
from memoryserves.presentation import render
from memoryserves.store import KeyConflict
from memoryserves.web import context as ctx
from memoryserves.web import error_page, import_failed

logger = logging.getLogger(__name__)

LOGIN_FAILED = "User name or password incorrect."
LOG_TAIL_BYTES = 256 * 1024

_dummy_hash: str | None = None


def dummy_hash() -> str:
    """A scrypt hash of a random password, checked when the user name is unknown."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = auth.hash_password(secrets.token_urlsafe(16))
    return _dummy_hash


def require_post() -> None:
    if cherrypy.request.method != "POST":
        cherrypy.response.headers["Allow"] = "POST"
        raise cherrypy.HTTPError(405)


def set_privs(privs: dict, data) -> dict:
    """2.x ``set_privs``: each ``role.priv`` checkbox present in ``data`` grants it."""
    for role, actions in privs.items():
        for action in actions:
            actions[action] = f"{role}.{action}" in data
    return privs


def user_view(user) -> dict:
    return {"id": user.id, "name": user.name, "role": user.role}


class Admin:
    def __init__(self, state):
        self.state = state

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def index(self):
        context = ctx.init_context(self.state, title="Memory Serves :: Admin")
        context["can_import_legacy"] = app.store_is_empty(self.state.store)
        return render("admin_index.html", context)

    @cherrypy.expose
    def importlegacy(self):
        """"Import 2.x data..." and "Retry import" (C8): GET shows the page, POST imports.

        Allowed in import-failed mode or into an empty store, from the server computer or for a
        ``site_admin`` (``import_failed.may_import``); ``app.import_into`` refuses anything else.
        """
        state = self.state
        if not import_failed.may_import(state):
            cherrypy.response.status = 403
            return error_page(state, 403, "Only an admin, or a browser on the computer that runs Memory Serves, can import 2.x data.")
        if cherrypy.request.method != "POST":
            if state.store is None:
                return import_failed.page(state, 200)
            context = ctx.init_context(state, title="Memory Serves :: Import 2.x data", data_folder=str(state.data_folder),
                                       empty=app.store_is_empty(state.store), import_path=import_failed.IMPORT_PATH)
            return render("import_legacy.html", context)
        try:
            report = app.import_into(state)
        except app.ImportRefused:
            ctx.feedback_error(app.EMPTY_ONLY)
            raise cherrypy.HTTPRedirect(import_failed.IMPORT_PATH, 303) from None
        except LegacyImportError as exc:
            ctx.feedback_error(str(exc))
            raise cherrypy.HTTPRedirect("/", 303) from None
        if report is None:
            ctx.feedback_info(f"No Memory Serves 2.x data found in {state.data_folder}.")
            raise cherrypy.HTTPRedirect(import_failed.IMPORT_PATH, 303)
        ctx.log_info(state, report.banner())
        ctx.feedback_success(report.banner())
        raise cherrypy.HTTPRedirect("/", 303)


class Log:
    def __init__(self, state):
        self.state = state

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def index(self):
        entries = self.state.store.list_log()
        return render("log_index.html", ctx.init_context(self.state, title="Memory Serves :: Log", entries=entries))

    def log_text(self) -> str:
        path = self.state.log_file
        if path is None or not path.exists():
            return ""
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - LOG_TAIL_BYTES))
            return f.read().decode("utf-8", "replace")

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def errorlog(self):
        context = ctx.init_context(self.state, title="Memory Serves :: Server Error Log", errlog=self.log_text())
        return render("log_error.html", context)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def serverlog(self):
        """2.x showed CherryPy's access log; 3.x has one server log (C9), shown here too."""
        context = ctx.init_context(self.state, title="Memory Serves :: Server Access Log", accesslog=self.log_text())
        return render("log_server.html", context)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def clear(self):
        require_post()
        self.state.store.clear_log()
        ctx.feedback_success("Cleared log.")
        raise cherrypy.HTTPRedirect("/log/", 303)


class Users:
    def __init__(self, state):
        self.state = state

    @property
    def store(self):
        return self.state.store

    def get_user(self, userid):
        user = self.store.get_user(ctx.to_int(userid))
        if user is None:
            ctx.feedback_error(f"User with id {userid} not found")
            raise cherrypy.HTTPRedirect("/users/", 303)
        return user

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def index(self):
        context = ctx.init_context(self.state, title="Memory Serves :: Users")
        context["users"] = [user_view(u) for u in self.store.list_users()]
        return render("users_index.html", context)

    @cherrypy.expose
    def view(self, userid):
        user = self.get_user(userid)
        me = ctx.current_user(self.state)
        if not ctx.can(self.state, "site_admin", me) and (me is None or me.id != user.id):
            ctx.feedback_error("You must be an admin to view another user's account.")
            raise cherrypy.HTTPRedirect(ctx.login_url(ctx.current_page()), 303)
        context = ctx.init_context(self.state, title=f"Memory Serves :: View User {user.name}")
        context["viewuser"] = user_view(user)
        return render("users_view.html", context)

    # ------------------------------------------------------------------------ first admin

    @cherrypy.expose
    def welcome(self):
        if self.store.list_users():
            raise cherrypy.HTTPRedirect("/", 303)
        return render("users_welcome.html", ctx.init_context(self.state, title="Memory Serves :: Welcome"))

    @cherrypy.expose
    def submitwelcome(self, name="", password="", confirm="", **_ignored):
        require_post()
        if self.store.list_users():
            ctx.feedback_error("Memory Serves already has an admin. Log in to add users.")
            raise cherrypy.HTTPRedirect("/", 303)
        if not name or not password:
            ctx.feedback_error("Name or password field empty")
            raise cherrypy.HTTPRedirect("/users/welcome", 303)
        if password != confirm:
            ctx.feedback_error("Passwords did not match")
            raise cherrypy.HTTPRedirect("/users/welcome", 303)
        try:
            user = self.store.create_user(name, "admin", auth.hash_password(password), ip=ctx.remote_ip())
        except (KeyConflict, ValueError) as details:
            ctx.feedback_error(f"Could not create the account: {details}")
            raise cherrypy.HTTPRedirect("/users/welcome", 303) from None
        ctx.log_in(user)
        ctx.log_info(self.state, f"Created admin account '{user.name}'")
        ctx.feedback_success(f"Successfully created admin account for {user.name}.")
        raise cherrypy.HTTPRedirect("/", 303)

    # ------------------------------------------------------------------------ add, edit, delete

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def add(self):
        return render("users_add.html", ctx.init_context(self.state, title="Memory Serves :: Add User"))

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def submitadd(self, name="", password="", confirm="", role="user", **_ignored):
        require_post()
        if password != confirm:
            ctx.feedback_error("Passwords did not match")
            raise cherrypy.HTTPRedirect("/users/add", 303)
        if not name or not password:
            ctx.feedback_error("Name or password field empty")
            raise cherrypy.HTTPRedirect("/users/add", 303)
        try:
            user = self.store.create_user(name, role, auth.hash_password(password))
        except (KeyConflict, ValueError) as details:
            ctx.feedback_error(f"Could not create the account: {details}")
            raise cherrypy.HTTPRedirect("/users/add", 303) from None
        ctx.log_info(self.state, f"Created new user account: {user.name}")
        ctx.feedback_success("Successfully created account.")
        raise cherrypy.HTTPRedirect(f"/users/view/{user.id}", 303)

    def editable(self, userid):
        """The user to edit, if the session may: ``site_admin``, or the user themselves."""
        me = ctx.current_user(self.state)
        if me is None:
            ctx.feedback_error("You must be logged in to edit account info.")
            raise cherrypy.HTTPRedirect("/users/login/?next=/", 303)
        user = self.get_user(userid)
        is_admin = ctx.can(self.state, "site_admin", me)
        if not is_admin and user.id != me.id:
            ctx.feedback_error("You must be an admin to edit another user's account.")
            raise cherrypy.HTTPRedirect("/", 303)
        return user, is_admin

    @cherrypy.expose
    def edit(self, userid):
        user, is_admin = self.editable(userid)
        context = ctx.init_context(self.state, title=f"Memory Serves :: Edit Info for User {user.name}")
        context["edituser"] = user_view(user)
        context["can_set_role"] = is_admin
        return render("users_edit.html", context)

    @cherrypy.expose
    def submitedit(self, userid, name="", password="", confirm="", role=None, **_ignored):
        require_post()
        user, is_admin = self.editable(userid)
        fields = {}
        if role is not None and role != user.role:
            if not is_admin:
                ctx.feedback_error("You cannot change your role.")
                raise cherrypy.HTTPRedirect(f"/users/edit/{user.id}", 303)
            fields["role"] = role
        if password or confirm:
            if password != confirm:
                ctx.feedback_error("Passwords did not match")
                raise cherrypy.HTTPRedirect(f"/users/edit/{user.id}", 303)
            fields["password_hash"] = auth.hash_password(password)
        if name and name != user.name:
            fields["name"] = name
        try:
            user = self.store.update_user(user.id, fields)
        except (KeyConflict, ValueError) as details:
            ctx.feedback_error(f"Could not save the account: {details}")
            raise cherrypy.HTTPRedirect(f"/users/edit/{user.id}", 303) from None
        ctx.log_info(self.state, f"Edited user account: {user.name}")
        ctx.feedback_success("Successfully edited account.")
        raise cherrypy.HTTPRedirect(f"/users/view/{user.id}", 303)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def delete(self, userid):
        require_post()
        user = self.get_user(userid)
        self.store.delete_user(user.id)
        ctx.log_info(self.state, f"Deleted user '{user.name}'")
        ctx.feedback_success(f"Deleted user '{user.name}'.")
        raise cherrypy.HTTPRedirect("/users/", 303)

    # ------------------------------------------------------------------------ log in and out

    @cherrypy.expose
    def login(self, next="/"):
        context = ctx.init_context(self.state, title="Memory Serves :: Log in", next=ctx.safe_next(next))
        return render("login.html", context)

    @cherrypy.expose
    def submitlogin(self, next="/", name="", password="", **_ignored):
        require_post()
        next_url = ctx.safe_next(next)
        user = self.store.get_user_by_name(name) if name else None
        stored = user.password_hash if user else None
        # Every path does one scrypt check, so timing doesn't tell an unknown name or a fast
        # imported ``md5$`` hash from a current one: unknown names and non-scrypt hashes are
        # also checked against a dummy scrypt hash.
        if stored is None or not stored.startswith("scrypt$"):
            auth.verify_password(password, dummy_hash())
        ok, needs_rehash = auth.verify_password(password, stored) if stored else (False, False)
        if user is None or not ok:
            ctx.feedback_error(LOGIN_FAILED)
            raise cherrypy.HTTPRedirect(ctx.login_url(next_url), 303)
        if needs_rehash:
            self.store.update_user(user.id, {"password_hash": auth.hash_password(password)})
        ctx.log_in(user)
        ctx.log_info(self.state, f"User '{user.name}' logged in")
        ctx.feedback_success(f"Welcome, {user.name}.")
        raise cherrypy.HTTPRedirect(next_url, 303)

    @cherrypy.expose
    def logout(self, next="/"):
        require_post()
        user = ctx.current_user(self.state)
        if user is not None:
            ctx.log_info(self.state, f"User '{user.name}' logged out")
        ctx.log_out()
        ctx.feedback_success("You have been logged out.")
        raise cherrypy.HTTPRedirect(ctx.safe_next(next), 303)

    # ------------------------------------------------------------------------ permissions

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def permissions(self):
        context = ctx.init_context(self.state, title="Memory Serves :: Users :: Permissions")
        context["privs"] = ctx.privileges(self.state)
        return render("users_permissions.html", context)

    @cherrypy.expose
    @ctx.requires_priv("site_admin")
    def submitpermissions(self, **kwds):
        require_post()
        privs = set_privs(auth.default_privileges(), kwds)
        privs["admin"]["site_admin"] = True  # an admin can't lock every admin out
        self.state.store.set_setting("privileges", privs)
        ctx.log_info(self.state, "Configured user permissions")
        ctx.feedback_success("Configured user preferences.")
        raise cherrypy.HTTPRedirect("/users/", 303)
