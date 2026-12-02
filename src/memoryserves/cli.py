"""``memoryserves-cli``: the command line (contract C1).

Subcommands are registered in ``COMMANDS`` by ``add_<name>_command`` functions; steps 06 and 08
add ``import-legacy`` and ``export`` the same way. This step has:

- ``serve``: run the server (2.x ``launch_app``). If a Memory Serves already answers on the
  port, open the browser at it instead.
- ``reset-admin``: replaces 2.x ``ClearUsers.py``. Sets the password of the ``admin`` user
  (creating it if needed), typed at a prompt that doesn't echo, and leaves everything else alone.
"""

import argparse
import getpass
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path

from memoryserves import __version__, app, auth, settings
from memoryserves.store import Store

ADMIN_NAME = "admin"
ICON_PATH = Path(__file__).parent / "static" / "MemoryServes.ico"

Command = Callable[[argparse.Namespace], int]
COMMANDS: dict[str, Command] = {}


def _print_err(message: str) -> None:
    print(message, file=sys.stderr)


# ---------------------------------------------------------------------------- serve


def add_serve_command(subparsers) -> None:
    parser = subparsers.add_parser("serve", help="run the Memory Serves server")
    parser.add_argument("--port", type=int, default=app.DEFAULT_PORT, help="port (default %(default)s; 0 picks one)")
    parser.add_argument("--host", default="0.0.0.0",
                        help="address to listen on (default: all, so Felix on other computers can connect)")
    parser.add_argument("--data-folder", help="data folder (default %%ProgramData%%\\MemoryServes\\data)")
    parser.add_argument("--threads", type=int, default=settings.NUM_THREADS,
                        help="worker threads (default %(default)s)")
    parser.add_argument("--no-browser", action="store_true", help="don't open the web browser")
    parser.add_argument("--tray", action="store_true", help=argparse.SUPPRESS)  # the GUI entry point
    COMMANDS["serve"] = serve


def browser_url(host: str, port: int) -> str:
    shown = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    return f"http://{shown}:{port}/"


def serve(args: argparse.Namespace) -> int:
    if args.port and app.already_running(args.port):
        url = browser_url("127.0.0.1", args.port)
        print(f"Memory Serves is already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    data_folder = app.resolve_data_folder(args.data_folder)
    server = app.start(data_folder, host=args.host, port=args.port, threads=args.threads)
    url = browser_url(args.host, server.port)
    print(f"Memory Serves {__version__} is running at {url} (data folder {data_folder})")
    try:
        if not args.no_browser:
            webbrowser.open(url)
        store = server.state.store
        if args.tray and (store is None or store.get_setting("show_systray_icon", True)):
            from memoryserves import tray

            tray.run_with_server(server, url, ICON_PATH)
        else:
            server.wait()
    finally:
        server.stop()
        server.close()
    return 0


# ---------------------------------------------------------------------------- reset-admin


def add_reset_admin_command(subparsers) -> None:
    parser = subparsers.add_parser("reset-admin", help="set the admin user's password (creating the user if needed)")
    parser.add_argument("--data-folder", help="data folder (default %%ProgramData%%\\MemoryServes\\data)")
    COMMANDS["reset-admin"] = reset_admin


def ask_new_password(prompt: Callable[[str], str] | None = None) -> str | None:
    """The new password, typed twice without echo; None (after a message) if it won't do."""
    prompt = prompt or getpass.getpass
    password = prompt("New password for admin: ")
    if not password:
        _print_err("The password can't be empty.")
        return None
    if prompt("Type it again: ") != password:
        _print_err("The passwords didn't match.")
        return None
    return password


def reset_admin(args: argparse.Namespace) -> int:
    password = ask_new_password()
    if password is None:
        return 1
    data_folder = app.resolve_data_folder(args.data_folder)
    data_folder.mkdir(parents=True, exist_ok=True)
    store_path = data_folder / app.STORE_NAME
    app.run_legacy_import_if_needed(data_folder, store_path)
    store = Store.open(store_path)
    try:
        password_hash = auth.hash_password(password)
        user = store.get_user_by_name(ADMIN_NAME)
        if user is None:
            store.create_user(ADMIN_NAME, "admin", password_hash)
            action = "Created the admin user"
        else:
            store.update_user(user.id, {"password_hash": password_hash, "role": "admin"})
            action = "Reset the admin user's password"
        privileges = store.get_setting("privileges")
        if privileges and not privileges.get("admin", {}).get("site_admin"):
            privileges.setdefault("admin", {})["site_admin"] = True
            store.set_setting("privileges", privileges)
        store.add_log("info", f"{action} (memoryserves-cli reset-admin)", "reset-admin")
    finally:
        store.close()
    print(f"{action}. Log in as '{ADMIN_NAME}' with the new password.")
    return 0


# ---------------------------------------------------------------------------- main

COMMAND_ADDERS = [add_serve_command, add_reset_admin_command]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memoryserves-cli", description="Memory Serves translation memory server")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for add in COMMAND_ADDERS:
        add(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run a subcommand; returns the exit code (C1)."""
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
