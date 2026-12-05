"""Per-request helpers for the web handlers (replaces 2.1.3's ``cherrybase.py``).

The session holds only the logged-in user's id (``user_id``) and credential stamp
(``auth.credential_stamp``), the CSRF token and the flash messages. The user is re-read from the
store on every request, so deleting or demoting a user takes effect at once, and a session ends
when its user's password or role changes (whoever changed it). Privileges come from the store
(``auth.has_priv``).
"""

import functools
import logging
import urllib.parse
from functools import partial

import cherrypy

from memoryserves import __version__, auth
from memoryserves.model import User
from memoryserves.presentation import post_button, render_messages
from memoryserves.web import csrf

logger = logging.getLogger(__name__)

SESSION_USER = "user_id"
SESSION_STAMP = "user_stamp"
SESSION_MESSAGES = "msgs"


# ---------------------------------------------------------------------------- users and privileges


def current_user(state) -> User | None:
    """The logged-in user as the store has it now, or None. A session whose user is gone, or
    whose password or role has changed since it logged in, is logged out."""
    user_id = cherrypy.session.get(SESSION_USER)
    if user_id is None or state.store is None:
        return None
    user = state.store.get_user(user_id)
    if user is None or cherrypy.session.get(SESSION_STAMP) != auth.credential_stamp(user):
        cherrypy.session.pop(SESSION_USER, None)
        cherrypy.session.pop(SESSION_STAMP, None)
        return None
    return user


def log_in(user: User) -> None:
    """Start a fresh session for ``user`` (a new session id, so a planted id is useless)."""
    messages = cherrypy.session.get(SESSION_MESSAGES, [])
    cherrypy.session.regenerate()
    cherrypy.session.clear()
    cherrypy.session[SESSION_MESSAGES] = messages
    cherrypy.session[SESSION_USER] = user.id
    cherrypy.session[SESSION_STAMP] = auth.credential_stamp(user)
    csrf.new_token()


def log_out() -> None:
    cherrypy.session.pop(SESSION_USER, None)
    cherrypy.session.pop(SESSION_STAMP, None)
    cherrypy.session.regenerate()
    csrf.new_token()


def privileges(state) -> dict:
    """The stored privileges, else the new-install defaults (C4)."""
    stored = state.store.get_setting("privileges") if state.store is not None else None
    return stored or auth.default_privileges()


def can(state, priv: str, user: User | None = None) -> bool:
    user = current_user(state) if user is None else user
    return auth.has_priv(auth.role_for(user), priv, privileges(state))


def remote_ip() -> str:
    return cherrypy.request.remote.ip or ""


def attribution(state) -> str:
    """``created_by``/``modified_by`` for an edit made in the web UI (C4 ``attribute_user``)."""
    return auth.attribute_user(current_user(state), remote_ip(), state.store)


def login_url(next_url: str) -> str:
    return "/users/login/?" + urllib.parse.urlencode({"next": next_url})


def requires_priv(*privs: str):
    """Handler decorator (replaces 2.x ``cherrybase.requires_priv``).

    Without the privilege, the request is redirected to the login page, which shows the 2.x
    message "User role <role> not authorized for privilege <priv>". Nothing is changed.
    """
    for priv in privs:
        if priv not in auth.PRIVILEGES:
            raise ValueError(f"unknown privilege {priv!r}")

    def wrap(func):
        @functools.wraps(func)
        def wrapper(self, *args, **kwargs):
            user = current_user(self.state)
            role = auth.role_for(user)
            granted = privileges(self.state)
            for priv in privs:
                if not auth.has_priv(role, priv, granted):
                    msg = f"User role {role} not authorized for privilege {priv}"
                    logger.info("%s (%s)", msg, cherrypy.request.path_info)
                    feedback_error(msg)
                    raise cherrypy.HTTPRedirect(login_url(safe_next(current_page())), 303)
            return func(self, *args, **kwargs)

        return wrapper

    return wrap


# ---------------------------------------------------------------------------- messages


def add_message(kind: str, text: str, link: tuple[str, str] | None = None) -> None:
    """Queue a flash message for the next page. ``text`` is plain text (escaped when shown)."""
    msgs = list(cherrypy.session.get(SESSION_MESSAGES, []))
    msgs.append((kind, text, link) if link else (kind, text))
    cherrypy.session[SESSION_MESSAGES] = msgs


def feedback_success(text: str, link: tuple[str, str] | None = None) -> None:
    add_message("success", text, link)


def feedback_info(text: str) -> None:
    add_message("info", text)


def feedback_error(text: str) -> None:
    add_message("error", text)


def pop_messages() -> list:
    msgs = cherrypy.session.get(SESSION_MESSAGES, [])
    if msgs:
        cherrypy.session[SESSION_MESSAGES] = []
    return list(msgs)


def set_results_message(count: int) -> None:
    if not count:
        feedback_error("Sorry, no matches")
    else:
        feedback_info(f"Found {count} matches")


# ---------------------------------------------------------------------------- pages


def current_page() -> str:
    """The request path (with its query string for a GET), for "next" links."""
    request = cherrypy.request
    path = request.path_info
    if request.method == "GET" and request.query_string:
        path += "?" + request.query_string
    return path


def safe_next(target, default: str = "/") -> str:
    """``target`` if it is a path on this server, else ``default`` (no open redirects)."""
    if not isinstance(target, str) or not target.startswith("/") or target.startswith("//"):
        return default
    if "\\" in target or any(ord(c) < 32 for c in target):
        return default
    parts = urllib.parse.urlsplit(target)
    if parts.scheme or parts.netloc:
        return default
    return target


def init_context(state, **kwds) -> dict:
    """The values every page template gets (2.x ``init_context``)."""
    user = current_user(state)
    granted = privileges(state)
    role = auth.role_for(user)
    token = csrf.token()

    def has(priv: str) -> bool:
        return auth.has_priv(role, priv, granted)

    context = {
        "msg": render_messages(pop_messages()),
        "is_admin": has("site_admin"),
        # 2.1.3 gave every role every privilege, and the import keeps them: say so to whoever can fix it.
        "anon_site_admin_warning": has("site_admin") and auth.has_priv("anon", "site_admin", granted),
        "can": has,
        "logged_in": user is not None,
        "user": user,
        "current_page": current_page(),
        "login_link": login_url(current_page()),
        "version": __version__,
        "csrf_token": token,
        "post_button": partial(post_button, csrf_token=token),
        "title": "Memory Serves",
    }
    context.update(kwds)
    return context


def log_info(state, message: str) -> None:
    _log(state, "info", message)


def log_warning(state, message: str) -> None:
    _log(state, "warn", message)


def _log(state, severity: str, message: str) -> None:
    logger.info("%s: %s", severity, message)
    if state.store is not None:
        state.store.add_log(severity, message, attribution(state))


def to_int(value) -> int:
    """A URL or form integer; anything else is a 404 rather than a 500."""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise cherrypy.NotFound() from None
