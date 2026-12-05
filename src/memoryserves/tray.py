"""The system tray icon (port of 2.1.3's ``SysTrayIcon.py``, pywin32).

The menu has Open, Help and Quit. Double-clicking the icon opens Memory Serves in the browser.
Quit removes the icon, ends the tray's message loop and calls ``on_quit``, which stops the
server. The Windows calls go through ``api`` (``win32gui``, ``win32con`` and
``win32gui_struct``), so tests pass a fake and nothing is shown.
"""

import logging
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

logger = logging.getLogger(__name__)

HOVER_TEXT = "Memory Serves"
FIRST_ID = 1023
# The hidden window's class and title. packaging/MemoryServes.iss finds the running tray app with
# them and posts WM_CLOSE to quit it cleanly, so change them there too (tests/test_installer_script.py).
WINDOW_CLASS = "MemoryServesTray"
WINDOW_TITLE = "MemoryServesTray"
WM_TRAY = 20  # offset from WM_USER of the icon's callback message


@dataclass(frozen=True)
class MenuItem:
    id: int
    text: str
    action: Callable[[], None]


def win32() -> SimpleNamespace:
    """The real pywin32 modules, imported only when a tray icon is shown."""
    import win32con
    import win32gui
    import win32gui_struct

    return SimpleNamespace(gui=win32gui, con=win32con, struct=win32gui_struct)


class TrayIcon:
    """A notification-area icon with a popup menu. ``run`` blocks in the message loop."""

    def __init__(self, icon_path: Path | None, url: str, on_quit: Callable[[], None], *,
                 hover_text: str = HOVER_TEXT, open_url: Callable[[str], object] = webbrowser.open,
                 api: SimpleNamespace | None = None):
        self.icon_path = icon_path
        self.url = url
        self.on_quit = on_quit
        self.hover_text = hover_text
        self.open_url = open_url
        self.api = api
        self.hwnd = None
        self.notify_id = None
        self.quitting = False
        self.menu = [
            MenuItem(FIRST_ID, "Open", self.open),
            MenuItem(FIRST_ID + 1, "Help", self.help),
            MenuItem(FIRST_ID + 2, "Quit", self.quit),
        ]
        self.menu_by_id = {item.id: item for item in self.menu}

    # ------------------------------------------------------------------------ menu actions

    def open(self) -> None:
        self.open_url(self.url)

    def help(self) -> None:
        self.open_url(self.url.rstrip("/") + "/help/")

    def quit(self) -> None:
        """Close the window; its WM_DESTROY (``destroy``) removes the icon and calls ``on_quit``."""
        if self.hwnd is not None:
            self.api.gui.DestroyWindow(self.hwnd)
        else:
            self.destroy(None, None, None, None)

    def execute_menu_option(self, item_id: int) -> None:
        item = self.menu_by_id.get(item_id)
        if item is not None:
            logger.debug("Tray menu: %s", item.text)
            item.action()

    # ------------------------------------------------------------------------ window messages

    def message_map(self) -> dict:
        con, gui = self.api.con, self.api.gui
        return {
            gui.RegisterWindowMessage("TaskbarCreated"): self.restart,
            con.WM_DESTROY: self.destroy,
            con.WM_COMMAND: self.command,
            con.WM_USER + WM_TRAY: self.notify,
        }

    def command(self, hwnd, msg, wparam, lparam):
        self.execute_menu_option(self.api.gui.LOWORD(wparam))

    def notify(self, hwnd, msg, wparam, lparam):
        con = self.api.con
        if lparam == con.WM_LBUTTONDBLCLK:
            self.open()
        elif lparam == con.WM_RBUTTONUP:
            self.show_menu()
        return True

    def restart(self, hwnd, msg, wparam, lparam):
        """Explorer restarted: add the icon again."""
        self.refresh_icon(self.api.gui.NIM_ADD)

    def destroy(self, hwnd, msg, wparam, lparam):
        if self.quitting:
            return
        self.quitting = True
        if self.notify_id is not None:
            try:
                self.api.gui.Shell_NotifyIcon(self.api.gui.NIM_DELETE, (self.hwnd, 0))
            except Exception:  # the icon may already be gone (Explorer restarted)
                logger.debug("Tray icon was already removed", exc_info=True)
        if self.hwnd is not None:
            self.api.gui.PostQuitMessage(0)
        self.on_quit()

    # ------------------------------------------------------------------------ icon and menu

    def load_icon(self):
        gui, con = self.api.gui, self.api.con
        if self.icon_path is not None and Path(self.icon_path).is_file():
            flags = con.LR_LOADFROMFILE | con.LR_DEFAULTSIZE
            return gui.LoadImage(0, str(self.icon_path), con.IMAGE_ICON, 0, 0, flags)
        return gui.LoadIcon(0, con.IDI_APPLICATION)

    def refresh_icon(self, message) -> None:
        gui, con = self.api.gui, self.api.con
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        self.notify_id = (self.hwnd, 0, flags, con.WM_USER + WM_TRAY, self.load_icon(), self.hover_text)
        gui.Shell_NotifyIcon(message, self.notify_id)

    def show_menu(self) -> None:
        gui, con = self.api.gui, self.api.con
        menu = gui.CreatePopupMenu()
        for item in reversed(self.menu):
            packed, _extras = self.api.struct.PackMENUITEMINFO(text=item.text, wID=item.id)
            gui.InsertMenuItem(menu, 0, 1, packed)
        x, y = gui.GetCursorPos()
        gui.SetForegroundWindow(self.hwnd)
        gui.TrackPopupMenu(menu, con.TPM_LEFTALIGN, x, y, 0, self.hwnd, None)
        gui.PostMessage(self.hwnd, con.WM_NULL, 0, 0)

    # ------------------------------------------------------------------------ running

    def run(self) -> None:
        """Create the hidden window and the icon, then pump messages until Quit."""
        if self.api is None:
            self.api = win32()
        gui, con = self.api.gui, self.api.con
        window_class = gui.WNDCLASS()
        window_class.hInstance = gui.GetModuleHandle(None)
        window_class.lpszClassName = WINDOW_CLASS
        window_class.style = con.CS_VREDRAW | con.CS_HREDRAW
        window_class.hCursor = gui.LoadCursor(0, con.IDC_ARROW)
        window_class.hbrBackground = con.COLOR_WINDOW
        window_class.lpfnWndProc = self.message_map()
        atom = gui.RegisterClass(window_class)
        self.hwnd = gui.CreateWindow(atom, WINDOW_TITLE, con.WS_OVERLAPPED | con.WS_SYSMENU,
                                     0, 0, con.CW_USEDEFAULT, con.CW_USEDEFAULT, 0, 0,
                                     window_class.hInstance, None)
        gui.UpdateWindow(self.hwnd)
        self.refresh_icon(gui.NIM_ADD)
        gui.PumpMessages()

    def stop(self) -> None:
        """Close the icon from another thread (the server stopped some other way)."""
        if self.hwnd is not None and not self.quitting:
            self.api.gui.PostMessage(self.hwnd, self.api.con.WM_CLOSE, 0, 0)


def run_with_server(server, url: str, icon_path: Path | None, *, api: SimpleNamespace | None = None,
                    open_url: Callable[[str], object] = webbrowser.open) -> None:
    """Show the tray icon while ``server`` runs (blocks).

    The tray's Quit stops the server. If the server stops first (the web page's Quit), a watcher
    closes the icon. If the icon can't be shown, this waits for the server instead.
    """
    icon = TrayIcon(icon_path, url, server.stop, api=api, open_url=open_url)
    watcher = threading.Thread(target=_close_when_stopped, args=(server, icon), daemon=True)
    watcher.start()
    try:
        icon.run()
    except Exception:
        logger.exception("Failed to show the system tray icon; serving without it")
        server.stopped.wait()


def _close_when_stopped(server, icon: TrayIcon) -> None:
    server.stopped.wait()
    icon.stop()
