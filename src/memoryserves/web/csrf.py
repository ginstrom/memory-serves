"""CSRF protection for the web UI (design 5.2.3, 5.2.5).

Each session has a random token (``secrets.token_urlsafe(32)``). Every page form carries it as
the hidden field ``csrf_token``. The ``csrf`` tool checks it on every state-changing request
(anything but GET/HEAD/OPTIONS) before the handler runs: a missing or wrong token gets a 403
page and the handler never runs. The field is removed from the parameters, so handlers that
take ``**kwds`` never see it.

The session cookie is ``HttpOnly`` and ``SameSite=Strict`` (``session_cookie_flags``), which
already stops browsers from sending it on cross-site requests; the token is the second guard.
"""

import hmac
import logging
import secrets

import cherrypy

logger = logging.getLogger(__name__)

SESSION_KEY = "csrf_token"
FIELD = "csrf_token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def token() -> str:
    """The session's token, made on first use."""
    current = cherrypy.session.get(SESSION_KEY)
    if not current:
        current = new_token()
    return current


def new_token() -> str:
    value = secrets.token_urlsafe(32)
    cherrypy.session[SESSION_KEY] = value
    return value


def is_valid(sent) -> bool:
    expected = cherrypy.session.get(SESSION_KEY)
    if not expected or not isinstance(sent, str) or not sent:
        return False
    return hmac.compare_digest(sent.encode("utf-8"), expected.encode("utf-8"))


def check(render_error=None) -> None:
    """Tool body (``before_handler``): reject a state-changing request without the token."""
    request = cherrypy.serving.request
    if request.method in SAFE_METHODS:
        return
    # The token counts only in the request body: a query-string token leaks through logs,
    # history and the Referer header.
    request.params.pop(FIELD, None)
    body = getattr(request, "body", None)
    sent = body.params.get(FIELD) if body is not None and body.params else None
    if isinstance(sent, list):  # the field sent twice
        sent = None
    if is_valid(sent):
        return
    logger.warning("CSRF check failed: %s %s", request.method, request.path_info)
    response = cherrypy.serving.response
    response.status = 403
    response.headers["Content-Type"] = "text/html;charset=utf-8"
    response.body = render_error() if render_error is not None else b"Forbidden"
    request.handler = None


def session_cookie_flags(name: str = "session_id") -> None:
    """Tool body (``before_finalize``): ``HttpOnly; SameSite=Strict`` on the session cookie,
    plus headers that keep pages out of frames and stop content sniffing."""
    response = cherrypy.serving.response
    if name in response.cookie:
        response.cookie[name]["httponly"] = True
        response.cookie[name]["samesite"] = "Strict"
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")


def install_tools() -> None:
    """Register the tools on ``cherrypy.tools`` (idempotent)."""
    if not hasattr(cherrypy.tools, "ms_csrf"):
        cherrypy.tools.ms_csrf = cherrypy.Tool("before_handler", check, priority=60)
    if not hasattr(cherrypy.tools, "ms_cookie_flags"):
        cherrypy.tools.ms_cookie_flags = cherrypy.Tool("before_finalize", session_cookie_flags, priority=90)
