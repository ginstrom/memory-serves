"""Import-failed mode for the web UI (contract C8) and who may run a 2.x import.

While the startup import of 2.x data has failed there is no store. The
``tools.ms_import_failed_page`` tool then answers every page (static files aside) with the error
and a **Retry import** button, except ``/admin/importlegacy``, which runs the retry.

With no store there are no users to log in as, so the computer that runs Memory Serves stands in
for an admin: a request from a loopback address may run the import. With a store, a
``site_admin`` may too (the import itself refuses unless the store is empty).

Trusting loopback has two caveats:

* A reverse proxy on the same computer makes every request look local. Anyone who puts
  Memory Serves behind one must block ``/admin/importlegacy`` at the proxy (see the manual).
* DNS rebinding: a web page on another site can point its own name at 127.0.0.1 and post to
  this server from the user's browser. Such a request carries that site's name in its
  ``Host`` header, so loopback is trusted only when ``Host`` names this computer: a loopback
  name or address, or the host Memory Serves was configured to show (``state.host``).
"""

import ipaddress

import cherrypy

from memoryserves.presentation import render
from memoryserves.web import context as ctx

IMPORT_PATH = "/admin/importlegacy"


LOOPBACK_NAMES = ("localhost", "localhost.")


def host_name(header: str) -> str:
    """The host part of a ``Host`` header, lowercased, without port or IPv6 brackets."""
    header = header.strip().lower()
    if header.startswith("["):
        return header[1:].partition("]")[0]
    if header.count(":") == 1:
        return header.partition(":")[0]
    return header


def is_local_host(name: str, configured: str) -> bool:
    if not name:  # no Host, or only a port: not a name of this computer
        return False
    if name in LOOPBACK_NAMES or name.endswith(".localhost") or name == configured.strip().lower():
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def from_server_computer(state) -> bool:
    """Whether the request comes from a browser on this computer (see the module notes)."""
    try:
        if not ipaddress.ip_address(ctx.remote_ip()).is_loopback:
            return False
    except ValueError:
        return False
    header = cherrypy.serving.request.headers.get("Host", "")
    return is_local_host(host_name(header), state.host)


def may_import(state) -> bool:
    return from_server_computer(state) or (state.store is not None and ctx.can(state, "site_admin"))


def page(state, status: int = 503) -> bytes:
    """The import-failed page."""
    from memoryserves.app import IMPORT_FAILED_MESSAGE

    cherrypy.serving.response.status = status
    context = ctx.init_context(
        state, title="Memory Serves :: 2.x import failed", summary=IMPORT_FAILED_MESSAGE,
        error=state.import_error or "", data_folder=str(state.data_folder), can_retry=may_import(state),
        import_path=IMPORT_PATH,
    )  # fmt: skip
    return render("import_failed.html", context)


def _page_tool(state) -> None:
    """Tool body (``before_handler``): in import-failed mode, every page is the error page."""
    if state.store is not None:
        return
    request = cherrypy.serving.request
    if request.path_info.rstrip("/") == IMPORT_PATH:
        return
    response = cherrypy.serving.response
    response.body = page(state)
    response.headers["Content-Type"] = "text/html;charset=utf-8"
    request.handler = None


def install_tools() -> None:
    if not hasattr(cherrypy.tools, "ms_import_failed_page"):
        cherrypy.tools.ms_import_failed_page = cherrypy.Tool("before_handler", _page_tool, priority=60)
