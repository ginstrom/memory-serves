r"""Runs the [Code] section of ``packaging/MemoryServes.iss`` in a real Inno Setup uninstaller.

The installer under test is a small one built here: the shipped script's own [Code], around a
stand-in program. Every name that could reach a real Memory Serves on this computer (program,
window class, AppId, 2.1.3's settings.cfg, the ProgramData folder) is replaced, and it installs per
user into a temporary folder, so it needs no administrator rights. Skipped without Inno Setup 6.
"""

import os
import shutil
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest

ISS = Path(__file__).resolve().parent.parent / "packaging" / "MemoryServes.iss"
CSC = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]


def find_iscc() -> str | None:
    folders = [os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles(x86)", "")]
    installed = [Path(folder) / "Inno Setup 6" / "ISCC.exe" for folder in folders]
    return next((str(path) for path in installed if path.is_file()), shutil.which("iscc"))


ISCC = find_iscc() if sys.platform == "win32" else None
pytestmark = pytest.mark.skipif(not ISCC or not CSC.is_file(), reason="needs Windows, Inno Setup 6 and csc.exe")

# With a window name: a hidden window of that class, which quits on WM_CLOSE and leaves a
# "clean-quit" file, like the tray app. Without one: just runs. Ends by itself after two minutes.
PROGRAM = r"""
using System; using System.IO; using System.Runtime.InteropServices; using System.Threading;
class Program {
    delegate IntPtr Proc(IntPtr w, uint m, IntPtr a, IntPtr b);
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] struct WndClass {
        public uint style; public Proc proc; public int a, b; public IntPtr instance, icon, cursor, brush;
        public string menu, name; }
    [StructLayout(LayoutKind.Sequential)] struct Msg {
        public IntPtr w; public uint m; public IntPtr a, b; public uint time; public int x, y; }
    [DllImport("user32", CharSet = CharSet.Unicode)] static extern ushort RegisterClassW(ref WndClass c);
    [DllImport("user32", CharSet = CharSet.Unicode)] static extern IntPtr CreateWindowExW(uint ex, string cls,
        string title, uint style, int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr inst, IntPtr p);
    [DllImport("user32", CharSet = CharSet.Unicode)] static extern IntPtr DefWindowProcW(IntPtr w, uint m, IntPtr a, IntPtr b);
    [DllImport("user32")] static extern int GetMessageW(out Msg m, IntPtr w, uint a, uint b);
    [DllImport("user32")] static extern IntPtr DispatchMessageW(ref Msg m);
    [DllImport("user32")] static extern void PostQuitMessage(int code);
    static Proc proc = (w, m, a, b) => { if (m == 2) PostQuitMessage(0); return DefWindowProcW(w, m, a, b); };
    static void Main(string[] args) {
        var limit = new Thread(() => { Thread.Sleep(120000); Environment.Exit(3); });
        limit.IsBackground = true; limit.Start();
        if (args.Length > 1) {
            var c = new WndClass(); c.proc = proc; c.name = args[1]; RegisterClassW(ref c);
            CreateWindowExW(0, args[1], args[1], 0, 0, 0, 0, 0, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
        }
        File.WriteAllText(args[0] + ".ready", "");
        if (args.Length == 1) Thread.Sleep(Timeout.Infinite);
        Msg msg; while (GetMessageW(out msg, IntPtr.Zero, 0, 0) > 0) DispatchMessageW(ref msg);
        File.WriteAllText(args[0] + ".clean-quit", "");
    }
}
"""


@dataclass
class Outcome:
    exit_code: int
    log: str
    program_left: bool
    other_file_left: bool
    uninstaller_left: bool
    still_running: bool
    clean_quit: bool
    retry_exit_code: int | None = None
    left_after_retry: bool | None = None


def shipped_code(name: str, folder: Path, *, can_kill: bool) -> str:
    """The shipped [Code], with every name that could touch a real Memory Serves replaced."""
    text = ISS.read_text(encoding="utf-8")
    text = text[text.index("\n[Code]\n"):]  # the header, not a comment that names it
    changes = {
        "'MemoryServesTray'": f"'{name}'",
        "'memoryserves.exe'": f"'{name}.exe'",
        "'memoryserves-cli.exe'": f"'{name}-c.exe'",
        r"{localappdata}\MemoryServes\settings.cfg": rf"{folder}\none\settings.cfg",
        r"{commonappdata}\Memory Serves 3": rf"{folder}\none",
    }
    if not can_kill:
        # Stands in for a program taskkill can't end (another user's elevated copy, a hung one).
        changes[r"{sys}\taskkill.exe"] = r"{sys}\no-such-taskkill.exe"
    for old, new in changes.items():
        assert old in text, f"{old} is no longer in the script; update this test"
        text = text.replace(old, new)
    return text


def uninstall_case(folder: Path, program: Path, other_find: Path, *, running: bool, window: bool = False,
                   can_kill: bool = True, find_first: bool = False) -> Outcome:  # fmt: skip
    name = "mstest" + uuid.uuid4().hex[:10]
    windows = os.environ["SystemRoot"]
    path = rf"{windows}\System32;{windows}"
    env = dict(os.environ, PATH=rf"{other_find};{path}" if find_first else path)
    folder.mkdir()
    app = folder / "app"
    script = folder / "test.iss"
    script.write_text(
        f"[Setup]\nAppId={name}\nAppName={name}\nAppVersion=1\nDefaultDirName={app}\nPrivilegesRequired=lowest\n"
        f"OutputDir={folder}\nOutputBaseFilename=setup\nCloseApplications=no\nDisableProgramGroupPage=yes\n"
        f'[Files]\nSource: "{program}"; DestDir: "{{app}}"; DestName: "{name}.exe"\n'
        f'Source: "{script}"; DestDir: "{{app}}"; DestName: "other.txt"\n'
        + shipped_code(name, folder, can_kill=can_kill),
        encoding="utf-8-sig",
    )
    subprocess.run([ISCC, "/Q", str(script)], check=True, timeout=60)
    subprocess.run([str(folder / "setup.exe"), *SILENT], check=True, timeout=60)
    exe, uninstaller, marker = app / f"{name}.exe", app / "unins000.exe", folder / "program"
    process = None
    try:
        if running:
            process = subprocess.Popen([str(exe), str(marker), *([name] if window else [])], cwd=folder)
            deadline = time.monotonic() + 20
            while not Path(f"{marker}.ready").exists():
                assert time.monotonic() < deadline and process.poll() is None, "the stand-in program did not start"
                time.sleep(0.05)
        log = folder / "uninstall.log"
        done = subprocess.run([str(uninstaller), *SILENT, f"/LOG={log}"], check=False, env=env, timeout=90)
        outcome = Outcome(
            exit_code=done.returncode, log=log.read_text(encoding="utf-8-sig"), program_left=exe.exists(),
            other_file_left=(app / "other.txt").exists(), uninstaller_left=uninstaller.exists(),
            still_running=process is not None and process.poll() is None,
            clean_quit=Path(f"{marker}.clean-quit").exists(),
        )  # fmt: skip
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(10)
    if uninstaller.exists():  # what the user does next: quit it, and uninstall again
        outcome.retry_exit_code = subprocess.run([str(uninstaller), *SILENT], check=False, env=env, timeout=60).returncode
        outcome.left_after_retry = exe.exists()
    return outcome


CASES = {
    "not running": {"running": False},
    "tray app": {"running": True, "window": True},
    "no tray icon": {"running": True},
    "another find.exe on PATH": {"running": True, "window": True, "find_first": True},
    "can't be stopped": {"running": True, "can_kill": False},
}


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory) -> dict[str, Outcome]:
    """All the cases, run at the same time: they share nothing, and mostly wait."""
    root = tmp_path_factory.mktemp("uninstall")
    (root / "program.cs").write_text(PROGRAM, encoding="utf-8")
    program = root / "program.exe"
    subprocess.run([str(CSC), "/nologo", "/target:winexe", f"/out:{program}", str(root / "program.cs")],
                   check=True, timeout=60)  # fmt: skip
    # Like Git's and Cygwin's find.exe, which take other arguments: it only fails.
    other_find = root / "unix-tools"
    other_find.mkdir()
    (root / "find.cs").write_text("class Find { static int Main() { return 1; } }", encoding="utf-8")
    subprocess.run([str(CSC), "/nologo", f"/out:{other_find / 'find.exe'}", str(root / "find.cs")],
                   check=True, timeout=60)  # fmt: skip
    with ThreadPoolExecutor(len(CASES)) as pool:
        futures = {case: pool.submit(uninstall_case, root / f"case{number}", program, other_find, **options)
                   for number, (case, options) in enumerate(CASES.items())}  # fmt: skip
        return {case: future.result() for case, future in futures.items()}


@pytest.mark.parametrize("case", ["not running", "tray app", "no tray icon", "another find.exe on PATH"])
def test_a_silent_uninstall_stops_the_program_and_removes_its_files(outcomes, case):
    outcome = outcomes[case]
    assert outcome.exit_code == 0, outcome.log
    assert not outcome.still_running
    assert not outcome.program_left and not outcome.other_file_left, outcome.log


def test_the_tray_app_is_asked_to_quit_not_killed(outcomes):
    assert outcomes["tray app"].clean_quit


def test_an_uninstall_that_cannot_stop_the_program_fails_and_removes_nothing(outcomes):
    # memory-serves #1: it went on, left the locked files, dropped its uninstall entry and returned 0.
    outcome = outcomes["can't be stopped"]
    assert outcome.still_running  # the case is what it says
    assert outcome.exit_code != 0, outcome.log
    assert outcome.program_left and outcome.other_file_left and outcome.uninstaller_left


def test_after_that_failure_uninstalling_again_works(outcomes):
    outcome = outcomes["can't be stopped"]
    assert outcome.retry_exit_code == 0
    assert outcome.left_after_retry is False
