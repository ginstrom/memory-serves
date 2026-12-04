"""Import-failed mode for the web UI (contract C8) and who may run a 2.x import.

While the startup import of 2.x data has failed there is no store. The
``tools.ms_import_failed_page`` tool then answers every page (static files aside) with the error
and a **Retry import** button, except ``/admin/importlegacy``, which runs the retry.

With no store there are no users to log in as, so the computer that runs Memory Serves stands in
for an admin: a request from a loopback address may run the import. With a store, a
``site_admin`` may too (the import itself refuses unless the store is empty).
"""

import ipaddress

import cherrypy

from memoryserves.presentation import render
from memoryserves.web import context as ctx

IMPORT_PATH = "/admin/importlegacy"


def from_server_computer() -> bool:
    try:
        return ipaddress.ip_address(ctx.remote_ip()).is_loopback
    except ValueError:
        return False


def may_import(state) -> bool:
    return from_server_computer() or (state.store is not None and ctx.can(state, "site_admin"))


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
