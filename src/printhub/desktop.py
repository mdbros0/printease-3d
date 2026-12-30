"""The installed Windows app: a tray icon that keeps the server running, with no console window.

    pythonw -m printhub.desktop                start (or just open the page if it already runs)
    pythonw -m printhub.desktop --background   the same without opening the browser (start with Windows)
    pythonw -m printhub.desktop --quit         stop a running one (the installer does this before an update)
    pythonw -m printhub.desktop --uninstall    switch off the phone address (the uninstaller does this)

The server is a child process in a Windows job, so quitting (or a crash of this program) also stops the slicer
and everything else the server started. A server that stops by itself is started again.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx

from orcaslicer_mcp import paths

from . import update
from .config import default_config_path, load_settings

NAME = paths.APP_FOLDER
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
FIRST_PORT = 8484
RETRY_S = (2, 5, 10, 30)  # wait before starting a stopped server again; the last one repeats
STEADY_S = 60  # ran this long: the next stop counts as the first again
CHECK_FIRST_S, CHECK_EVERY_S = 60, 24 * 3600
WAKE_S = 600  # how often to see whether a check is due: one long sleep would stand still while the PC sleeps
TROUBLE = 3  # stops in a row before the person is told

log = logging.getLogger("printease")


def port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def first_settings(path: Path, free=port_free) -> None:
    """On the very first start, pick a port nobody uses and keep it: the phone's address depends on it."""
    if path.exists():
        return
    port = next((p for p in range(FIRST_PORT, FIRST_PORT + 100, 2) if free(p) and free(p + 1)), FIRST_PORT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {NAME} settings\nport = {port}\nshare_port = {port + 1}\n", encoding="utf-8")


def retry_delay(stops: int) -> int:
    return RETRY_S[min(stops, len(RETRY_S)) - 1]


class Server:
    """Runs the server and starts it again when it stops."""

    def __init__(self, command: list[str], on_trouble=lambda: None) -> None:
        self.command = command
        self.on_trouble = on_trouble
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._job = None
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._end()
        self._thread.join(10)

    def _end(self) -> None:
        import win32job

        with self._lock:
            job, self._job = self._job, None
        if job:
            win32job.TerminateJobObject(job, 1)

    def _spawn(self) -> subprocess.Popen:
        import win32job

        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        env = {**os.environ, "PRINTHUB_NO_BROWSER": "1", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        p = subprocess.Popen(self.command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        win32job.AssignProcessToJobObject(job, int(p._handle))
        with self._lock:
            self._job = job
        return p

    def _run(self) -> None:
        stops = 0
        while not self._stop.is_set():
            began = time.monotonic()
            try:
                p = self._proc = self._spawn()
                threading.Thread(target=self._copy_log, args=(p,), daemon=True).start()
                log.info("server started (process %s)", p.pid)
                if self._stop.is_set():  # asked to stop while it was starting
                    self._end()
                code = p.wait()
            except OSError as e:
                code = e
            self._end()  # whatever it left running would keep the port
            if self._stop.is_set():
                return
            stops = 1 if time.monotonic() - began > STEADY_S else stops + 1
            log.warning("server stopped (%s); starting again in %s s", code, retry_delay(stops))
            if stops == TROUBLE:
                self.on_trouble()
            self._stop.wait(retry_delay(stops))

    @staticmethod
    def _copy_log(p: subprocess.Popen) -> None:
        for line in p.stdout:
            log.info(line.decode("utf-8", "replace").rstrip())


def answers(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return True
    except OSError:
        return False


def launch_command() -> str:
    """What Windows runs at sign-in."""
    named = Path(sys.executable).with_name(f"{NAME}.exe")  # the installer's copy of pythonw.exe
    exe = named if named.is_file() else Path(sys.executable).with_name("pythonw.exe")
    return f'"{exe}" -m printhub.desktop --background'


def starts_with_windows() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, NAME)
        return True
    except OSError:
        return False


def set_starts_with_windows(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass


def window_class(data_dir: Path) -> str:
    """One running app per data folder; the hidden window's class name is how a second start finds the first."""
    # not resolve(): Windows can redirect the folder, and then the answer changes once the folder exists
    name = os.path.normcase(os.path.abspath(data_dir))
    return "PrintEase3D-" + hashlib.sha256(name.encode()).hexdigest()[:12]


class Tray:
    ICON_MESSAGE = 0x0400 + 20
    OPEN, PHONE, AUTOSTART, QUIT, UPDATE, SHOW_UPDATE = 1, 2, 3, 4, 5, 6

    def __init__(self, cls: str, port: int) -> None:
        import win32con
        import win32gui

        self.url = f"http://localhost:{port}/"
        self.port = port
        self.updates: Updates | None = None
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32gui.GetModuleHandle(None)
        wc.lpszClassName = cls
        wc.lpfnWndProc = {
            win32gui.RegisterWindowMessage("TaskbarCreated"): self._taskbar_restarted,
            win32con.WM_DESTROY: self._destroy,
            win32con.WM_ENDSESSION: self._session_end,
            win32con.WM_COMMAND: self._command,
            self.ICON_MESSAGE: self._icon_event,
        }
        win32gui.RegisterClass(wc)
        self.hwnd = win32gui.CreateWindow(cls, NAME, 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
        self.icon = win32gui.LoadImage(0, str(Path(__file__).with_name("printease.ico")), win32con.IMAGE_ICON, 0, 0,
                                       win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
        self._show()

    def _data(self, *more):
        import win32gui

        return (self.hwnd, 0, win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP, self.ICON_MESSAGE, self.icon, NAME, *more)

    def _show(self) -> None:
        import win32gui

        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, self._data())
        except win32gui.error:  # no taskbar yet; TaskbarCreated comes when there is one
            log.info("no taskbar yet for the tray icon")

    def notify(self, text: str) -> None:
        import win32gui

        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, (self.hwnd, 0, win32gui.NIF_INFO, self.ICON_MESSAGE, self.icon, NAME, text, 10, NAME))
        except win32gui.error:
            log.info("could not show: %s", text)

    def open(self, page: str = "") -> None:
        """Open the page once the server answers."""
        def go() -> None:
            for _ in range(120):
                if answers(self.port):
                    webbrowser.open(self.url + page)
                    return
                time.sleep(0.5)
        threading.Thread(target=go, daemon=True).start()

    def _taskbar_restarted(self, *_a) -> int:
        self._show()
        return 0

    def _destroy(self, *_a) -> int:
        import win32gui

        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 0))
        except win32gui.error:
            pass
        win32gui.PostQuitMessage(0)
        return 0

    def _session_end(self, _hwnd, _msg, ending, _l) -> int:
        if ending:
            self._destroy()
        return 0

    def _icon_event(self, _hwnd, _msg, _w, event) -> int:
        import win32con

        if event == win32con.WM_LBUTTONUP:
            self.open()
        elif event == win32con.WM_RBUTTONUP:
            self._menu()
        return 0

    def _menu(self) -> None:
        import win32con
        import win32gui

        m = win32gui.CreatePopupMenu()
        new = self.updates.found() if self.updates else None
        for item, text in (*(((self.SHOW_UPDATE, f"Update to {new['version']}"), (None, "")) if new else ()),
                           (self.OPEN, f"Open {NAME}"), (self.PHONE, "Use on your phone"), (None, ""),
                           (self.AUTOSTART, "Start with Windows"), (self.QUIT, "Quit")):
            flags = win32con.MF_SEPARATOR if item is None else win32con.MF_STRING
            if item == self.AUTOSTART and starts_with_windows():
                flags |= win32con.MF_CHECKED
            win32gui.AppendMenu(m, flags, item or 0, text)
        win32gui.SetForegroundWindow(self.hwnd)  # or the menu stays open when clicking elsewhere
        x, y = win32gui.GetCursorPos()
        win32gui.TrackPopupMenu(m, win32con.TPM_LEFTALIGN | win32con.TPM_BOTTOMALIGN, x, y, 0, self.hwnd, None)
        win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
        win32gui.DestroyMenu(m)

    def _command(self, _hwnd, _msg, w, _l) -> int:
        import win32gui

        item = w & 0xFFFF
        if item == self.OPEN:
            self.open()
        elif item == self.PHONE:
            self.open("#phone")
        elif item == self.SHOW_UPDATE:
            self.open("#settings")  # the button there first checks that nothing is printing
        elif item == self.UPDATE and self.updates:
            self.updates.install()
        elif item == self.AUTOSTART:
            set_starts_with_windows(not starts_with_windows())
        elif item == self.QUIT:
            win32gui.DestroyWindow(self.hwnd)
        return 0


class Updates:
    """Looks for a newer version once a day, and installs it when the person presses Update in the app."""

    def __init__(self, data_dir: Path, current: str, notify, run=subprocess.Popen, client=httpx.Client) -> None:
        self.data_dir, self.current, self.notify, self.run, self.client = data_dir, current, notify, run, client
        self._busy = threading.Lock()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        shutil.rmtree(self.data_dir / "update", ignore_errors=True)  # the installer of the last update
        time.sleep(CHECK_FIRST_S)
        self.check()
        while True:
            time.sleep(WAKE_S)
            if update.due(self.data_dir, CHECK_EVERY_S):
                self.check()
            else:
                self.tell()  # the app may have found one

    def found(self) -> dict | None:
        return update.found(self.data_dir, self.current)

    def check(self) -> None:
        try:
            with self.client() as c:
                update.check(self.data_dir, self.current, c)
        except (update.UpdateError, OSError) as e:
            log.info("no update check: %s", e)
        self.tell()

    def tell(self) -> None:
        new = self.found()
        try:
            if new and update.tell(self.data_dir, new["version"]):
                self.notify(f"Version {new['version']} is ready. Click the icon and choose Me > Settings to update.")
        except OSError as e:
            log.info("could not note the update: %s", e)

    def install(self) -> None:
        threading.Thread(target=self._install, daemon=True).start()

    def _install(self) -> None:
        if not self._busy.acquire(blocking=False):
            return
        try:
            with self.client() as c:
                r = update.look(c)
                if not update.newer(r.version, self.current):
                    raise update.UpdateError("There is no newer version any more")
                update.save(self.data_dir, r.version)
                exe = update.download(c, r, self.data_dir / "update")
            log.info("installing %s", r.version)
            self.run([str(exe), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])  # it stops this program, updates and starts it again
        except (update.UpdateError, OSError) as e:
            log.warning("update failed: %s", e)
            note = update.found(self.data_dir, self.current)
            if note:
                update.save(self.data_dir, note["version"], str(e))
            self.notify(f"The update did not work: {e}")
        finally:
            self._busy.release()


def ask_update(data_dir: Path) -> bool:
    """From the server: tell the running tray app to update. False when there is none."""
    if sys.platform != "win32":
        return False
    import win32con
    import win32gui

    hwnd = _find(window_class(data_dir))
    if hwnd:
        win32gui.PostMessage(hwnd, win32con.WM_COMMAND, Tray.UPDATE, 0)
    return bool(hwnd)


def _find(cls: str) -> int:
    import win32gui

    try:
        return win32gui.FindWindow(cls, None)
    except win32gui.error:
        return 0


def quit_running(cls: str, wait_s: float = 20) -> bool:
    """Ask the running app to stop; True when none is left."""
    import win32con
    import win32gui

    hwnd = _find(cls)
    if not hwnd:
        return True
    import win32api
    import win32event
    import win32process

    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    try:
        proc = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except win32api.error:
        proc = None
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)  # the default handler destroys the window
    if proc is None:
        return not _find(cls)
    # the process, not just the window: its files must be free before an update replaces them
    return win32event.WaitForSingleObject(proc, int(wait_s * 1000)) == win32event.WAIT_OBJECT_0


def _message(text: str) -> None:
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, NAME, 0x30)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cls = window_class(paths.data_dir())
    if "--uninstall" in argv:  # after --quit; nothing here may stop the uninstaller
        try:
            from . import prusa_link

            prusa_link.give_back(paths.data_dir())
        except Exception:  # noqa: BLE001
            pass
        try:
            from . import phone

            phone.disable(load_settings().port)
        except Exception:  # noqa: BLE001
            pass
        return 0
    if "--quit" in argv:
        return 0 if quit_running(cls) else 1
    import win32api
    import win32event
    import win32gui
    import winerror

    first_settings(default_config_path())
    try:
        s = load_settings()
    except (ValueError, OSError) as e:  # a typing mistake in the settings file (TOML errors are ValueErrors)
        _message(f"The settings file has a mistake:\n{default_config_path()}\n\n{e}")
        return 1
    background = "--background" in argv
    mutex = win32event.CreateMutex(None, False, cls)  # held until this process ends
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        if not background:
            webbrowser.open(f"http://localhost:{s.port}/")
        return 0

    s.data_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(s.data_dir / "printease.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    tray = Tray(cls, s.port)
    trouble = f"{NAME} keeps stopping. Details are in {s.data_dir / 'printease.log'}"
    if port_free(s.port):
        port_note = trouble
    else:
        port_note = f"Another program is using port {s.port}, so {NAME} cannot start. Close it, or change the port in {default_config_path()}"
    server = Server([str(Path(sys.executable).with_name("python.exe")), "-m", "printhub.desktop_server"],
                    on_trouble=lambda: tray.notify(port_note))
    server.start()
    if s.check_updates and paths.installed():
        from .api.status import version

        tray.updates = Updates(s.data_dir, version(), tray.notify)
        tray.updates.start()
    if not background:
        tray.open()
    try:
        win32gui.PumpMessages()
    finally:
        server.stop()
        log.info("quit")
        del mutex
    return 0


if __name__ == "__main__":
    sys.exit(main())
