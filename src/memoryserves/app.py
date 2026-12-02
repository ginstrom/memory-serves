"""CherryPy wiring, logging, the data folder and the GUI entry point.

Ported from 2.1.3's ``main.py`` (``configure_application``, ``set_up_logging``,
``launch_app``, ``main``). The data folder and log file follow contract C9.

**Routes.** ``mount_routes`` is the one place that says what the server serves. The web UI is
mounted at ``/``; later steps mount their applications next to it (step 07: ``/api``). Every
application gets the same ``AppState``.
"""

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

from memoryserves import __version__, auth, settings
from memoryserves.store import Store

logger = logging.getLogger(__name__)

DEFAULT_PORT = settings.PORT  # 8765
STORE_NAME = "memoryserves.db"
LOG_NAME = "memoryserves.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 5
SERVER_HEADER = f"MemoryServes/{__version__}"


def _no_quit() -> None:
    """``AppState.request_quit`` when nothing is running (tests)."""


@dataclass
class AppState:
    """What the handlers share. ``store`` is None only in step 06's import-failed mode."""

    store: Store | None
    data_folder: Path
    host: str = "127.0.0.1"  # shown in connection strings
    port: int = DEFAULT_PORT
    log_file: Path | None = None
    tokens: auth.TokenStore | None = None
    request_quit: Callable[[], None] = field(default=_no_quit)

    def __post_init__(self):
        if self.tokens is None and self.store is not None:
            self.tokens = auth.TokenStore(self.store)


# ---------------------------------------------------------------------------- locations (C9)


def default_data_folder() -> Path:
    """``%ProgramData%\\MemoryServes\\data`` (2.x's default)."""
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "MemoryServes" / "data"


def log_folder_for(data_folder: Path) -> Path:
    """The logs sit beside the data folder: ``...\\MemoryServes\\logs``."""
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


# ---------------------------------------------------------------------------- step 06 hook


def run_legacy_import_if_needed(data_folder: Path, store_path: Path):
    """Import 2.x data on first start (contract C8). Returns an ``ImportReport`` or None."""
    # STEP 06: call legacy_import.run(data_folder, store_path) when store_path is absent.
    return


# ---------------------------------------------------------------------------- applications


def web_config(state: AppState) -> dict:
    """CherryPy configuration of the web UI application."""
    from memoryserves.web import STATIC_DIR, csrf, error_page

    csrf.install_tools()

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
            "tools.encode.on": True,
            "tools.encode.encoding": "utf-8",
            "request.show_tracebacks": False,
            "response.headers.server": SERVER_HEADER,
        },
        "/media": {
            "tools.staticdir.on": True,
            "tools.staticdir.dir": str(STATIC_DIR),
            "tools.sessions.on": False,
            "tools.ms_csrf.on": False,
        },
        "/favicon.ico": {
            "tools.staticfile.on": True,
            "tools.staticfile.filename": str(STATIC_DIR / "favicon.ico"),
            "tools.sessions.on": False,
            "tools.ms_csrf.on": False,
        },
    }


def mount_routes(tree: cherrypy._cptree.Tree, state: AppState) -> None:
    """Mount every application. Later steps add their line here (step 07: ``/api``)."""
    from memoryserves.web.main import Root

    tree.mount(Root(state), "/", config=web_config(state))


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
    report = run_legacy_import_if_needed(data_folder, store_path)
    store = Store.open(store_path)
    if report is not None:  # STEP 06 decides what else happens with the report.
        logger.info("Imported 2.x data: %s", report)

    state = AppState(
        store=store,
        data_folder=data_folder,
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
