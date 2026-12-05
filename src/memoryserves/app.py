"""CherryPy wiring, logging, the data folder and the GUI entry point.

Ported from 2.1.3's ``main.py`` (``configure_application``, ``set_up_logging``,
``launch_app``, ``main``). The data folder and log file follow contract C9.

**Routes.** ``mount_routes`` is the one place that says what the server serves. The web UI is
mounted at ``/``, the JSON API at ``/api`` and 2.x's ``/jsonapi`` (410) next to it. Every
application gets the same ``AppState``.
"""

import contextlib
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cherrypy

from memoryserves import __version__, auth, hosts, legacy_import, settings
from memoryserves.legacy_import import ImportReport, LegacyImportError
from memoryserves.store import Store

logger = logging.getLogger(__name__)

DEFAULT_PORT = settings.PORT  # 8765
APP_FOLDER = settings.APP_FOLDER  # "Memory Serves 3"
STORE_NAME = "memoryserves.db"
LOG_NAME = "memoryserves.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 5
SERVER_HEADER = f"MemoryServes/{__version__}"


def _no_quit() -> None:
    """``AppState.request_quit`` when nothing is running (tests)."""


@dataclass
class AppState:
    """What the handlers share.

    ``store`` is None only in import-failed mode (C8): the 2.x import failed at startup, and
    ``import_error`` says why. ``attach_store`` leaves that mode (or swaps in an imported store).
    """

    store: Store | None
    data_folder: Path
    host: str = "127.0.0.1"  # shown in connection strings
    port: int = DEFAULT_PORT
    log_file: Path | None = None
    tokens: auth.TokenStore | None = None
    request_quit: Callable[[], None] = field(default=_no_quit)
    import_error: str | None = None
    import_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self):
        if self.tokens is None and self.store is not None:
            self.tokens = auth.TokenStore(self.store)

    @property
    def store_path(self) -> Path:
        return Path(self.data_folder) / STORE_NAME

    def attach_store(self, store: Store) -> None:
        """Serve ``store`` from now on, with fresh API tokens; leaves import-failed mode."""
        self.store = store
        self.tokens = auth.TokenStore(store)
        self.import_error = None


# ---------------------------------------------------------------------------- locations (C9)


def default_data_folder() -> Path:
    """``%ProgramData%\\Memory Serves 3\\data``. Not 2.x's ``MemoryServes`` folder (see ``settings.APP_FOLDER``)."""
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / APP_FOLDER / "data"


def log_folder_for(data_folder: Path) -> Path:
    """The logs sit beside the data folder: ``...\\Memory Serves 3\\logs``."""
    return Path(data_folder).parent / "logs"


def resolve_data_folder(cli_value: str | os.PathLike | None, default: Path | None = None) -> Path:
    """The data folder: ``--data-folder`` if given. Otherwise the default folder, unless the
    store there has a ``data_folder`` setting naming another existing folder (one hop only)."""
    if cli_value:
        return Path(cli_value)
    default = Path(default) if default is not None else default_data_folder()
    store_path = default / STORE_NAME
    if store_path.exists():
        store = Store.open(store_path)
        try:
            configured = store.get_setting("data_folder")
        finally:
            store.close()
        if configured and Path(configured).is_dir() and Path(configured) != default:
            return Path(configured)
    return default


def setup_logging(log_dir: Path, level: int = logging.INFO) -> logging.Handler:
    """Log to ``<log_dir>/memoryserves.log``, rotated at 5 MB x 5 (C9)."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / LOG_NAME, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(level)
    # CherryPy's error log (tracebacks) doesn't propagate; send it to the same file.
    logging.getLogger("cherrypy.error").addHandler(handler)
    return handler


def remove_logging(handler: logging.Handler) -> None:
    logging.getLogger().removeHandler(handler)
    logging.getLogger("cherrypy.error").removeHandler(handler)
    handler.close()


def lan_host() -> str:
    """This computer's address on the network, for connection strings. Sends no packets."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


# ---------------------------------------------------------------------------- 2.x import (C8)

IMPORT_FAILED_MESSAGE = "Memory Serves could not import Memory Serves 2.x data. See the server log."
EMPTY_ONLY = "Import is only possible into an empty server."
IMPORT_TEMP_NAME = "memoryserves-import.db"


class ImportRefused(Exception):
    """The server already has data, so a 2.x import would mix with it."""


def legacy_2x_folders(env=None) -> list[Path]:
    """The folders 2.x kept its data in, in search order.

    2.x (``loc.get_local_app_data_folder``) used ``%ProgramData%\\MemoryServes`` if that was a
    folder, else ``%LOCALAPPDATA%\\MemoryServes`` of the user running it, with the data (and
    ``prefs.pickle``) in its ``data`` subfolder. Both are searched for 2.x data, ProgramData first
    (3.x never creates either: its own folder is ``APP_FOLDER``). Tests replace this function.
    """
    env = os.environ if env is None else env
    return [Path(env[var]) / "MemoryServes" / "data" for var in ("ProgramData", "LOCALAPPDATA") if env.get(var)]


def legacy_search_folders(data_folder: Path) -> list[Path]:
    """Where to look for 2.x data: the data folder itself, then ``legacy_2x_folders``."""
    return list(dict.fromkeys([Path(data_folder), *legacy_2x_folders()]))


def find_legacy_folder(data_folder: Path) -> Path:
    """The first of ``legacy_search_folders`` with 2.x data (or 2.x prefs that can't be read,
    so the import fails loudly rather than skipping them); ``data_folder`` if none has any."""
    for folder in legacy_search_folders(data_folder):
        try:
            if legacy_import.find_source(folder, legacy_import.read_prefs(folder)) is not None:
                return folder
        except Exception:  # noqa: BLE001 - unreadable 2.x prefs: import from here, and fail there
            return folder
    return Path(data_folder)


def run_legacy_import_if_needed(data_folder: Path, store_path: Path) -> ImportReport | None:
    """Import 2.x data on first start (contract C8): only while ``store_path`` doesn't exist.

    The 2.x data is looked for in ``data_folder``, then where 2.x kept it (``find_legacy_folder``).
    Returns the ``ImportReport``, or None if there was nothing to do. Raises
    ``LegacyImportError`` if the import failed; ``store_path`` is then still absent.
    """
    if Path(store_path).exists():
        return None
    report = legacy_import.run(find_legacy_folder(data_folder), store_path)
    if report is not None:
        logger.info("%s", report.banner())
    return report


def open_store(data_folder: Path, store_path: Path) -> tuple[Store | None, str | None]:
    """The store to serve, importing 2.x data on first start.

    Returns ``(store, None)``, or ``(None, error)`` for import-failed mode: the import failed,
    it is logged with its traceback, and ``store_path`` is not created.
    """
    try:
        run_legacy_import_if_needed(data_folder, store_path)
    except LegacyImportError as exc:
        logger.exception("The Memory Serves 2.x data import failed; starting in import-failed mode")
        return None, str(exc)
    return Store.open(store_path), None


def store_is_empty(store: Store) -> bool:
    return not store.list_memories() and not store.list_users()


def import_into(state: AppState) -> ImportReport | None:
    """Run the 2.x import for a running server ("Retry import" / "Import 2.x data...").

    In import-failed mode this imports to the store path and leaves the mode (with an empty store
    if the 2.x data is gone). Otherwise the store must be empty (``ImportRefused``): the import
    goes to a temporary file, which replaces the empty store. Returns the report, or None when
    there was no 2.x data (a running store is then left as it was). Raises ``LegacyImportError``.
    """
    with state.import_lock:
        store_path = state.store_path
        if state.store is None:
            try:
                report = run_legacy_import_if_needed(state.data_folder, store_path)
            except LegacyImportError as exc:
                logger.exception("Retrying the Memory Serves 2.x data import failed")
                state.import_error = str(exc)
                raise
            state.attach_store(Store.open(store_path))
            return report
        if not store_is_empty(state.store):
            raise ImportRefused(EMPTY_ONLY)
        temp = store_path.with_name(IMPORT_TEMP_NAME)
        try:
            legacy_import.remove_db(temp)
        except OSError as exc:
            raise LegacyImportError(f"Could not remove the leftover {temp}: {exc}") from exc
        report = legacy_import.run(find_legacy_folder(state.data_folder), temp)
        if report is None:
            return None
        _swap_in(state, temp, store_path)
        logger.info("%s", report.banner())
        return report


def _swap_in(state: AppState, temp: Path, store_path: Path) -> None:
    """Replace the (empty) open store with the imported file ``temp``.

    On failure the store at ``store_path`` (the old one, unless the rename happened) is opened and
    attached again, ``temp`` is removed, and ``LegacyImportError`` says what went wrong.
    """
    state.store.close()
    try:
        wal = Path(f"{store_path}-wal")
        if wal.exists() and wal.stat().st_size:  # closing the last connection checkpoints it
            raise OSError(f"{store_path} is still open elsewhere")
        wal.unlink(missing_ok=True)
        Path(f"{store_path}-shm").unlink(missing_ok=True)
        os.replace(temp, store_path)
        state.attach_store(Store.open(store_path))
    except Exception as exc:
        logger.exception("Could not swap in the imported 2.x data")
        state.attach_store(Store.open(store_path))
        with contextlib.suppress(OSError):
            legacy_import.remove_db(temp)
        raise LegacyImportError(f"The 2.x data was imported but could not replace the empty store: {exc}") from exc


def import_failed_api_error(state: AppState, method: str, path: str) -> tuple[int, dict] | None:
    """C5 import-failed mode for the JSON API: ``(500, error body)`` for every ``/api/v1/``
    path except ``GET /info``; None when the store is there or the path isn't under ``/api/v1/``."""
    if state.store is not None or not path.startswith("/api/v1/"):
        return None
    if method in ("GET", "HEAD") and path.rstrip("/") == "/api/v1/info":
        return None
    return 500, {"error": {"code": "internal", "message": IMPORT_FAILED_MESSAGE}}


def _import_failed_api_tool(state: AppState) -> None:
    """Tool body (``before_handler``): ``tools.ms_import_failed``, the same check as a CherryPy
    tool for a JSON app mounted on its own. ``/api/v1`` doesn't use it: ``api_v1.dispatch`` calls
    ``import_failed_api_error`` directly, so the check is in its single entry point."""
    request = cherrypy.serving.request
    error = import_failed_api_error(state, request.method, request.script_name + request.path_info)
    if error is None:
        return
    status, body = error
    response = cherrypy.serving.response
    response.status = status
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    response.body = json.dumps(body).encode("utf-8")
    request.handler = None


def install_tools() -> None:
    """Register ``tools.ms_import_failed`` and ``tools.ms_host_check`` (idempotent)."""
    if not hasattr(cherrypy.tools, "ms_import_failed"):
        cherrypy.tools.ms_import_failed = cherrypy.Tool("before_handler", _import_failed_api_tool, priority=10)
    if not hasattr(cherrypy.tools, "ms_host_check"):
        # on_start_resource: before the request body is read and before sessions and CSRF
        cherrypy.tools.ms_host_check = cherrypy.Tool("on_start_resource", _host_check_tool, priority=1)


# ---------------------------------------------------------------------------- Host check (DNS rebinding)

HOST_REFUSED = ("Memory Serves does not answer to this host name. Use the server computer's name or IP "
                "address, or ask an administrator to add the name under Allowed host names in Preferences.")
_HOST_REFUSED_PAGE = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Memory Serves :: Unknown host name</title>'
    "</head><body><h1>Unknown host name</h1><p>" + HOST_REFUSED + "</p></body></html>"
)


class HostRefused(cherrypy.HTTPError):
    """400 for a ``Host`` that ``hosts.is_allowed`` refuses: a plain page, or JSON under ``/api``."""

    def __init__(self, json_body: bool):
        super().__init__(400, HOST_REFUSED)
        self.json_body = json_body

    def set_response(self) -> None:
        response = cherrypy.serving.response
        response.status = 400
        response.headers.pop("Content-Length", None)
        response.headers["Cache-Control"] = "no-store"
        if self.json_body:
            response.headers["Content-Type"] = "application/json; charset=utf-8"
            response.body = json.dumps({"error": {"code": "bad_request", "message": HOST_REFUSED}}).encode("utf-8")
        else:
            response.headers["Content-Type"] = "text/html;charset=utf-8"
            response.body = _HOST_REFUSED_PAGE.encode("utf-8")


def _host_check_tool(state: AppState, json_body: bool = False) -> None:
    """Tool body (``on_start_resource``): refuse a request whose ``Host`` isn't one of this server's names."""
    header = cherrypy.serving.request.headers.get("Host")
    if hosts.is_allowed(header, state):
        return
    logger.warning("Refused a request for host name %r (not an allowed host name; DNS rebinding?)", header[:100])
    raise HostRefused(json_body)


def host_check_config(state: AppState, json_body: bool) -> dict:
    return {"tools.ms_host_check.on": True, "tools.ms_host_check.state": state,
            "tools.ms_host_check.json_body": json_body}  # fmt: skip


# ---------------------------------------------------------------------------- applications


def web_config(state: AppState) -> dict:
    """CherryPy configuration of the web UI application."""
    from memoryserves.web import STATIC_DIR, csrf, error_page, import_failed

    csrf.install_tools()
    import_failed.install_tools()
    install_tools()

    def csrf_error() -> bytes:
        return error_page(
            state, 403, "The form was out of date or came from another site. Go back, reload the page and try again."
        )

    return {
        "/": {
            "tools.sessions.on": True,
            "tools.sessions.httponly": True,
            "tools.sessions.timeout": 12 * 60,
            "tools.ms_csrf.on": True,
            "tools.ms_csrf.render_error": csrf_error,
            "tools.ms_cookie_flags.on": True,
            "tools.ms_import_failed_page.on": True,
            "tools.ms_import_failed_page.state": state,
            "tools.encode.on": True,
            "tools.encode.encoding": "utf-8",
            "request.show_tracebacks": False,
            "response.headers.server": SERVER_HEADER,
            **host_check_config(state, json_body=False),
        },
        "/media": {
            "tools.staticdir.on": True,
            "tools.staticdir.dir": str(STATIC_DIR),
            "tools.sessions.on": False,
            "tools.ms_csrf.on": False,
            "tools.ms_import_failed_page.on": False,
        },
        "/favicon.ico": {
            "tools.staticfile.on": True,
            "tools.staticfile.filename": str(STATIC_DIR / "favicon.ico"),
            "tools.sessions.on": False,
            "tools.ms_csrf.on": False,
            "tools.ms_import_failed_page.on": False,
        },
    }


def mount_routes(tree: cherrypy._cptree.Tree, state: AppState) -> None:
    """Mount every application: the web UI, the API and the 410 for 2.x's JSON API."""
    from memoryserves.api_v1 import ApiRoot, GoneRoot, api_config
    from memoryserves.web.main import Root

    install_tools()
    tree.mount(Root(state), "/", config=web_config(state))
    for root, path in ((ApiRoot(state), "/api"), (GoneRoot(), "/jsonapi")):  # JSON API v1, 410 for 2.x paths
        config = api_config()
        config["/"].update(host_check_config(state, json_body=True))
        tree.mount(root, path, config=config)


def build_tree(state: AppState, tree: cherrypy._cptree.Tree | None = None) -> cherrypy._cptree.Tree:
    """A CherryPy tree (a WSGI application) serving ``state``."""
    tree = tree if tree is not None else cherrypy._cptree.Tree()
    mount_routes(tree, state)
    return tree


# ---------------------------------------------------------------------------- running


def already_running(port: int, opener: Callable = urllib.request.urlopen) -> bool:
    """True if a Memory Serves already answers on ``port`` (the 2.x single-instance check)."""
    try:
        with opener(f"http://127.0.0.1:{port}/help", timeout=2) as response:
            return response.headers.get("Server", "").startswith("MemoryServes/")
    except (OSError, ValueError, urllib.error.URLError):
        return False


@dataclass
class Server:
    """A started server: its state and the address it is bound to."""

    state: AppState
    host: str
    port: int
    log_handler: logging.Handler | None = None
    stopped: threading.Event = field(default_factory=threading.Event)

    def wait(self) -> None:
        """Block until the server stops (from any thread). Ctrl+C stops it."""
        try:
            while not self.stopped.wait(0.5):  # a timeout keeps Ctrl+C working on Windows
                pass
        except KeyboardInterrupt:
            self.stop()

    def stop(self) -> None:
        if not self.stopped.is_set():
            cherrypy.engine.exit()

    def close(self) -> None:
        """After the engine has stopped: close the store and the log file."""
        cherrypy.engine.unsubscribe("exit", self.stopped.set)
        if self.state.store is not None:
            self.state.store.close()
        if self.log_handler is not None:
            remove_logging(self.log_handler)


def start(data_folder: Path, *, host: str = "0.0.0.0", port: int = DEFAULT_PORT,
          display_host: str | None = None, threads: int = settings.NUM_THREADS) -> Server:
    """Open (or import) the store, mount the applications and start CherryPy."""
    data_folder = Path(data_folder)
    data_folder.mkdir(parents=True, exist_ok=True)
    log_dir = log_folder_for(data_folder)
    handler = setup_logging(log_dir)
    store_path = data_folder / STORE_NAME
    store, import_error = open_store(data_folder, store_path)

    state = AppState(
        store=store,
        data_folder=data_folder,
        import_error=import_error,
        host=display_host or (lan_host() if host in ("0.0.0.0", "") else host),
        port=port,
        log_file=log_dir / LOG_NAME,
    )
    state.request_quit = lambda: threading.Timer(0.5, cherrypy.engine.exit).start()

    cherrypy.tree = cherrypy._cptree.Tree()
    build_tree(state, cherrypy.tree)
    cherrypy.config.update({
        "server.socket_host": host,
        "server.socket_port": port,
        "server.thread_pool": threads,
        "server.socket_timeout": 120,
        "engine.autoreload.on": False,
        "checker.on": False,
        "log.screen": False,
    })  # fmt: skip
    server = Server(state, host, port, handler)
    cherrypy.engine.subscribe("exit", server.stopped.set)
    cherrypy.engine.start()
    server.host, server.port = cherrypy.server.bound_addr[:2]
    state.port = server.port
    logger.info("Memory Serves %s listening on %s:%s (data folder %s)", __version__, server.host, server.port, data_folder)
    return server


def main() -> int:
    """GUI entry point (``memoryserves.exe``): serve with the tray icon and open the browser."""
    from memoryserves.cli import main as cli_main

    return cli_main(["serve", "--tray", *sys.argv[1:]])


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
