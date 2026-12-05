"""The tray icon (``tray.py``, port of 2.x ``SysTrayIcon.py`` and its tests), through a fake
pywin32 API: nothing is shown and the desktop isn't touched."""

import threading
from types import SimpleNamespace
from unittest import mock

from memoryserves import tray


def fake_api():
    con = SimpleNamespace(
        WM_DESTROY=2, WM_COMMAND=273, WM_USER=1024, WM_CLOSE=16, WM_NULL=0, WM_LBUTTONDBLCLK=515,
        WM_RBUTTONUP=517, WM_LBUTTONUP=514, LR_LOADFROMFILE=16, LR_DEFAULTSIZE=64, IMAGE_ICON=1,
        IDI_APPLICATION=32512, TPM_LEFTALIGN=0, CS_VREDRAW=1, CS_HREDRAW=2, IDC_ARROW=32512,
        COLOR_WINDOW=5, WS_OVERLAPPED=0, WS_SYSMENU=0x80000, CW_USEDEFAULT=0x80000000,
    )
    gui = mock.MagicMock()
    gui.NIM_ADD, gui.NIM_MODIFY, gui.NIM_DELETE = 0, 1, 2
    gui.NIF_MESSAGE, gui.NIF_ICON, gui.NIF_TIP = 1, 2, 4
    gui.LOWORD.side_effect = lambda value: value & 0xFFFF
    gui.GetCursorPos.return_value = (10, 20)
    gui.CreateWindow.return_value = 99
    gui.RegisterWindowMessage.return_value = 49000
    struct = mock.MagicMock()
    struct.PackMENUITEMINFO.side_effect = lambda **kw: (kw, None)
    return SimpleNamespace(gui=gui, con=con, struct=struct)


def make_icon(**kwargs):
    quits, opened = [], []
    icon = tray.TrayIcon(None, "http://127.0.0.1:8765/", lambda: quits.append(True),
                         open_url=opened.append, api=fake_api(), **kwargs)
    return icon, quits, opened


def test_menu_is_open_help_quit():
    icon, _, _ = make_icon()
    assert [item.text for item in icon.menu] == ["Open", "Help", "Quit"]


def test_open_and_help_open_the_browser():
    icon, _, opened = make_icon()
    icon.execute_menu_option(icon.menu[0].id)
    icon.execute_menu_option(icon.menu[1].id)
    assert opened == ["http://127.0.0.1:8765/", "http://127.0.0.1:8765/help/"]


def test_unknown_menu_id_is_ignored():
    icon, quits, opened = make_icon()
    icon.execute_menu_option(1)
    assert quits == [] and opened == []


def test_quit_destroys_window_and_stops_server_once():
    icon, quits, _ = make_icon()
    icon.hwnd = 99
    icon.notify_id = (99, 0)
    icon.command(99, 273, icon.menu[2].id, 0)
    icon.api.gui.DestroyWindow.assert_called_once_with(99)
    icon.destroy(99, 2, 0, 0)  # the WM_DESTROY that DestroyWindow sends
    icon.destroy(99, 2, 0, 0)
    assert quits == [True]
    icon.api.gui.Shell_NotifyIcon.assert_called_once_with(2, (99, 0))
    icon.api.gui.PostQuitMessage.assert_called_once_with(0)


def test_quit_without_window_still_stops_server():
    icon, quits, _ = make_icon()
    icon.quit()
    assert quits == [True]


def test_notify_double_click_opens_browser():
    icon, _, opened = make_icon()
    icon.show_menu = mock.Mock()
    icon.notify(99, 0, 0, icon.api.con.WM_LBUTTONDBLCLK)
    assert opened == ["http://127.0.0.1:8765/"]
    icon.show_menu.assert_not_called()


def test_notify_right_button_shows_menu():
    icon, _, opened = make_icon()
    icon.show_menu = mock.Mock()
    icon.notify(99, 0, 0, icon.api.con.WM_RBUTTONUP)
    icon.show_menu.assert_called_once()
    assert opened == []


def test_notify_left_button_does_nothing():
    icon, quits, opened = make_icon()
    icon.show_menu = mock.Mock()
    icon.notify(99, 0, 0, icon.api.con.WM_LBUTTONUP)
    icon.show_menu.assert_not_called()
    assert quits == [] and opened == []


def test_show_menu_builds_and_tracks_popup():
    icon, _, _ = make_icon()
    icon.hwnd = 99
    icon.show_menu()
    gui = icon.api.gui
    gui.CreatePopupMenu.assert_called_once()
    texts = [c.args[3]["text"] for c in gui.InsertMenuItem.call_args_list]
    assert texts == ["Quit", "Help", "Open"]  # inserted at the top, so shown Open, Help, Quit
    gui.TrackPopupMenu.assert_called_once()
    assert gui.TrackPopupMenu.call_args.args[2:4] == (10, 20)


def test_run_adds_icon_and_pumps_messages(tmp_path):
    ico = tmp_path / "x.ico"
    ico.write_bytes(b"\0")
    icon, _, _ = make_icon()
    icon.icon_path = ico
    icon.run()
    gui = icon.api.gui
    gui.RegisterClass.assert_called_once()
    gui.LoadImage.assert_called_once()
    assert gui.Shell_NotifyIcon.call_args.args[0] == gui.NIM_ADD
    assert icon.notify_id[5] == "Memory Serves"
    gui.PumpMessages.assert_called_once()


def test_the_window_has_the_class_and_title_the_installer_looks_for():
    # packaging/MemoryServes.iss finds the running tray app with FindWindow(WINDOW_CLASS, WINDOW_TITLE)
    # and posts WM_CLOSE to it, which is the clean quit (WM_CLOSE -> WM_DESTROY -> on_quit).
    assert (tray.WINDOW_CLASS, tray.WINDOW_TITLE) == ("MemoryServesTray", "MemoryServesTray")
    icon, _, _ = make_icon()
    icon.run()
    gui = icon.api.gui
    assert gui.WNDCLASS.return_value.lpszClassName == tray.WINDOW_CLASS
    assert gui.CreateWindow.call_args.args[1] == tray.WINDOW_TITLE


def test_wm_close_is_left_to_the_default_handler_so_the_window_is_destroyed():
    # The installer's WM_CLOSE only quits if the message map doesn't swallow WM_CLOSE.
    icon, _, _ = make_icon()
    assert icon.api.con.WM_CLOSE not in icon.message_map()
    assert icon.api.con.WM_DESTROY in icon.message_map()


def test_missing_icon_file_uses_default_icon():
    icon, _, _ = make_icon()
    icon.run()
    icon.api.gui.LoadIcon.assert_called_once()


def test_explorer_restart_readds_icon():
    icon, _, _ = make_icon()
    icon.restart(99, 0, 0, 0)
    assert icon.api.gui.Shell_NotifyIcon.call_args.args[0] == icon.api.gui.NIM_ADD


def test_stop_posts_close_from_another_thread():
    icon, _, _ = make_icon()
    icon.hwnd = 99
    icon.stop()
    icon.api.gui.PostMessage.assert_called_once_with(99, icon.api.con.WM_CLOSE, 0, 0)


class FakeServer:
    def __init__(self):
        self.stopped = threading.Event()
        self.stops = 0

    def stop(self):
        self.stops += 1
        self.stopped.set()


def test_run_with_server_tray_quit_stops_server():
    server = FakeServer()
    api = fake_api()

    def pump():  # the user picks Quit from the menu
        icon = api.gui.RegisterClass.call_args.args[0].lpfnWndProc[api.con.WM_COMMAND].__self__
        icon.execute_menu_option(tray.FIRST_ID + 2)
        icon.destroy(99, 2, 0, 0)

    api.gui.PumpMessages.side_effect = pump
    tray.run_with_server(server, "http://127.0.0.1:1/", None, api=api, open_url=lambda url: None)
    assert server.stops == 1


def test_run_with_server_web_quit_closes_icon():
    server = FakeServer()
    api = fake_api()
    closed = threading.Event()
    api.gui.PostMessage.side_effect = lambda *args: closed.set()

    def pump():  # the server stops from the web page; the watcher must close the window
        server.stopped.set()
        assert closed.wait(5)

    api.gui.PumpMessages.side_effect = pump
    tray.run_with_server(server, "http://127.0.0.1:1/", None, api=api, open_url=lambda url: None)
    api.gui.PostMessage.assert_called_with(99, api.con.WM_CLOSE, 0, 0)


def test_run_with_server_without_tray_waits_for_server():
    server = FakeServer()
    api = fake_api()
    api.gui.RegisterClass.side_effect = OSError("no desktop")
    threading.Timer(0.1, server.stopped.set).start()
    tray.run_with_server(server, "http://127.0.0.1:1/", None, api=api, open_url=lambda url: None)
    assert server.stopped.is_set()
