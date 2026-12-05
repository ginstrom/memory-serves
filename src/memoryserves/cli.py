"""``memoryserves-cli``: the command line (contract C1).

Subcommands are registered in ``COMMANDS`` by ``add_<name>_command`` functions:

- ``serve``: run the server (2.x ``launch_app``). If a Memory Serves already answers on the
  port, open the browser at it instead.
- ``reset-admin``: replaces 2.x ``ClearUsers.py``. Sets the password of the ``admin`` user
  (creating it if needed), typed at a prompt that doesn't echo, and leaves everything else alone.
- ``import-legacy <data_folder> [--db <path>]``: import 2.x data into a new store (contract C8).
- ``export <memory_id|all> --format felix|tmx --out <path> [--db <path>]``: write a memory as Felix XML
  or TMX, or every memory and glossary as a ZIP of Felix XML (R10; replaces Memory Serves Exporter).
"""

import argparse
import getpass
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path

from memoryserves import __version__, app, auth, export, legacy_import, settings
from memoryserves.legacy_import import LegacyImportError
from memoryserves.store import NotFound, Store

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
    parser.add_argument("--data-folder", help="data folder (default %%ProgramData%%\\Memory Serves 3\\data)")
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
    parser.add_argument("--data-folder", help="data folder (default %%ProgramData%%\\Memory Serves 3\\data)")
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
    try:
        app.run_legacy_import_if_needed(data_folder, store_path)
    except LegacyImportError as exc:
        _print_err(f"{app.IMPORT_FAILED_MESSAGE}\n{exc}")
        return 1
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


# ---------------------------------------------------------------------------- import-legacy


def add_import_legacy_command(subparsers) -> None:
    parser = subparsers.add_parser("import-legacy", help="import Memory Serves 2.x data into a new store")
    parser.add_argument("data_folder", help="the 2.x data folder (with data.pk or data.db)")
    parser.add_argument("--db", help="the store to create (default: memoryserves.db in the data folder)")
    COMMANDS["import-legacy"] = import_legacy


def import_legacy(args: argparse.Namespace) -> int:
    """Exit 0 with the banner text, 1 on failure (or an existing target), 2 with no 2.x data."""
    data_folder = Path(args.data_folder)
    target = Path(args.db) if args.db else data_folder / app.STORE_NAME
    if target.exists():
        _print_err(f"{target} already exists. Import 2.x data only into a new store.")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        report = legacy_import.run(data_folder, target)
    except LegacyImportError as exc:
        _print_err(str(exc))
        return 1
    if report is None:
        print(f"No Memory Serves 2.x data found in {data_folder}.")
        return 2
    print(report.banner())
    return 0


# ---------------------------------------------------------------------------- export


def _memory_id_or_all(value: str) -> int | str:
    if value == "all":
        return value
    if value.isascii() and value.isdigit():
        return int(value)
    raise argparse.ArgumentTypeError(f"{value!r} is not a memory ID or 'all'")


def add_export_command(subparsers) -> None:
    parser = subparsers.add_parser(
        "export", help="export a memory or glossary (or all of them as a ZIP) as Felix XML or TMX")
    parser.add_argument("memory", type=_memory_id_or_all, metavar="memory_id|all",
                        help="the memory's ID, or 'all' for a ZIP of every memory and glossary (felix only)")
    parser.add_argument("--format", required=True, choices=export.FORMATS, help="the file format")
    parser.add_argument("--out", required=True, help="the file to write (a folder: the file goes in it)")
    parser.add_argument("--db", help="the store to read (default: memoryserves.db in the default data folder)")
    parser.add_argument("--source-lang", help="TMX source language code (default: the memory's)")
    parser.add_argument("--target-lang", help="TMX target language code (default: the memory's)")
    COMMANDS["export"] = export_command


def export_command(args: argparse.Namespace) -> int:
    """Exit 0 and the path written; 1 (nothing written) if the store or memory is missing, or TMX
    languages are; 2 (argparse) for bad arguments."""
    db_path = Path(args.db) if args.db else app.resolve_data_folder(None) / app.STORE_NAME
    if not db_path.is_file():
        _print_err(f"Store not found: {db_path}")
        return 1
    if args.memory == "all" and args.format != "felix":
        _print_err("'export all' writes a ZIP of Felix XML files; use --format felix.")
        return 1
    store = Store.open(db_path)
    try:
        if args.memory == "all":
            data, name = export.all_zip(store), export.ALL_ZIP_NAME
        elif args.format == "felix":
            data, name = export.felix_xml(store, args.memory)
        else:
            data, name = export.tmx(store, args.memory, args.source_lang, args.target_lang)
    except NotFound:
        _print_err(f"There is no memory with ID {args.memory}.")
        return 1
    except export.LanguagesRequired:
        _print_err("The memory has no source and target language codes for TMX. "
                   "Give them with --source-lang and --target-lang (for example JA and EN-US).")
        return 1
    finally:
        store.close()
    out = Path(args.out)
    if out.is_dir():
        out = out / name
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data):,} bytes)")
    return 0


# ---------------------------------------------------------------------------- main

COMMAND_ADDERS = [add_serve_command, add_reset_admin_command, add_import_legacy_command, add_export_command]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memoryserves-cli", description="Memory Serves translation memory server")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for add in COMMAND_ADDERS:
        add(subparsers)
    return parser


def _tolerate_unencodable_output() -> None:
    """Names with characters the console's code page lacks (a Japanese memory name on a cp1252 or
    cp437 console) print as escapes instead of raising after the work is done."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def main(argv: list[str] | None = None) -> int:
    """Run a subcommand; returns the exit code (C1)."""
    _tolerate_unencodable_output()
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
