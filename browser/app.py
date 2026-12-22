"""Starts PhotoMap in the browser, keeps it to one running copy, and ends it when unused."""
import ctypes
import json
import logging
import logging.handlers
import msvcrt
import os
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from browser.index import database_path
from browser.server import LOG_NAME, Server, Session

TICK_SECONDS = 10
QUIET_TICKS = 30        # 5 minutes
START_TIMEOUT = 15      # for a copy that is just starting or ending
log = logging.getLogger(__name__)
open_page = webbrowser.open


def show_error(text):
    ctypes.windll.user32.MessageBoxW(None, text, "PhotoMap", 0x10010)   # error icon, in front


def ask_folder(first):
    """Must run in the main thread. Returns None if cancelled."""
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(parent=root, initialdir=first, mustexist=True,
                                         title="PhotoMap: choose the folder with your photos")
    finally:
        root.destroy()
    return os.path.normpath(folder) if folder else None


class IdleTimer:
    """Counts ticks, not time, so that a sleeping computer does not look like a closed page."""

    def __init__(self, ticks):
        self._limit = ticks
        self._quiet = 0

    def tick(self, seen, checking):
        self._quiet = 0 if seen or checking else self._quiet + 1
        return self._quiet >= self._limit


class App:
    """What the server needs from the program."""

    def __init__(self, data_dir):
        self._data_dir = data_dir
        self._settings = data_dir / "settings.json"
        self._lock = threading.Lock()
        self._pick = threading.Event()
        self._quit = threading.Event()
        self._choosing = False     # the folder dialog is open
        self._choosing_lock = threading.Lock()
        self.session = None

    def last_folder(self):
        try:
            folder = json.loads(self._settings.read_text(encoding="utf-8"))["folder"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return folder if isinstance(folder, str) and self.is_usable(folder) else None

    def is_usable(self, folder):
        """An offline folder is fine if its photos are already known."""
        # the database first: Windows can take 40 seconds to find out that a server is offline
        return database_path(self._data_dir, folder).exists() or os.path.isdir(folder)

    def open_folder(self, folder):
        folder = os.path.abspath(folder)
        if not self.is_usable(folder):
            log.warning("Folder not found: %s", folder)
            return
        with self._lock:
            old = self.session
            if old and os.path.normcase(old.root) == os.path.normcase(folder):
                old.start_check()
                return
            self.session = Session(folder, self._data_dir)
            self.session.start_check()
            self._settings.write_text(json.dumps({"folder": folder}), encoding="utf-8")
            if old:
                old.close()

    def pick_folder(self):
        self._pick.set()

    def quit(self):
        """Returns False if the folder dialog is open: the program ends when it is closed.

        wake() lets run() see it at once.
        """
        with self._choosing_lock:
            self._quit.set()
            return not self._choosing

    def wake(self):
        self._pick.set()

    def run(self, server):
        """Runs until no page has been open for a while, or until quit()."""
        timer = IdleTimer(QUIET_TICKS)
        while True:
            picking = self._pick.wait(TICK_SECONDS)
            if self._quit.is_set():
                return
            if picking:
                self._pick.clear()
                with self._choosing_lock:
                    if self._quit.is_set():
                        return
                    self._choosing = True
                try:
                    folder = ask_folder(self.session.root)
                finally:
                    with self._choosing_lock:
                        self._choosing = False
                if self._quit.is_set():
                    return
                if folder:
                    self.open_folder(folder)
            seen = server.seen.is_set() or picking or server.open_pages > 0
            server.seen.clear()
            if timer.tick(seen, self.session.checking):
                return


def _lock_file(path):
    """Returns the locked file, or None if another copy holds it. Windows frees it at exit."""
    file = open(path, "a+b")
    try:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        return file
    except OSError:
        file.close()
        return None


def folder_argument(text):
    folder = text.rstrip('"')   # "C:\folder\" arrives with a stray quote at the end
    if len(folder) == 2 and folder[1] == ":":
        folder += "\\"          # without it Windows means the current folder of that drive
    return os.path.abspath(folder)


def _opener(url):
    """Signs in to the running copy with the key in its url."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPCookieProcessor())
    opener.open(url, timeout=5).close()
    return opener


def _quit_running(running, data_dir):
    """Asks the running copy to end and returns when it has ended."""
    end = time.monotonic() + START_TIMEOUT
    asked = False
    while not (lock := _lock_file(data_dir / "lock")):
        try:
            url = json.loads(running.read_text(encoding="utf-8"))["url"]
        except (OSError, ValueError, KeyError, TypeError):
            url = ""        # it is just starting or ending
        if url is None:
            show_error("PhotoMap is waiting for a folder to be chosen.\n"
                       "Cancel that window, and PhotoMap ends.")
            return 1
        if url and not asked:
            try:
                with _opener(url).open(url.partition("/?")[0] + "/api/quit", b"{}", timeout=5) as answer:
                    choosing = answer.status == 202
                asked = True
            except OSError:
                choosing = False
            if choosing:
                show_error("PhotoMap ends as soon as its folder window is closed.")
                return 1
        if time.monotonic() > end:
            show_error("PhotoMap does not end.\nEnd it in Task Manager.")
            return 1
        time.sleep(0.2)
    lock.close()
    return 0


def _use_running(running, folder):
    """Opens the page of the running copy; returns False if it does not answer."""
    try:
        url = json.loads(running.read_text(encoding="utf-8"))["url"]
        if url is None:     # its folder dialog is open
            return True
        opener = _opener(url)
        if folder:
            base = url.partition("/?")[0]
            opener.open(base + "/api/open", json.dumps({"folder": folder}).encode(), timeout=30).close()
    except (OSError, ValueError, KeyError):
        return False
    open_page(url)
    return True


def _run(argv, data_dir):
    running = data_dir / "running.json"
    if argv == ["--quit"]:
        return _quit_running(running, data_dir)
    folder = folder_argument(argv[0]) if argv else None
    app = App(data_dir)
    if folder and not app.is_usable(folder):
        show_error(f"Folder not found: {folder}")
        return 1
    end = time.monotonic() + START_TIMEOUT
    while not (lock := _lock_file(data_dir / "lock")):
        if _use_running(running, folder):
            return 0
        if time.monotonic() > end:
            show_error("PhotoMap is already running but does not answer.\n"
                       "End it in Task Manager and try again.")
            return 1
        time.sleep(0.2)
    with lock:
        folder = folder or app.last_folder()
        if not folder:
            running.write_text('{"url": null}', encoding="utf-8")
            try:
                folder = ask_folder(None)
            finally:
                running.unlink(missing_ok=True)
        if not folder:
            return 0
        app.open_folder(folder)
        try:
            server = Server(app)
            server.start()
            try:
                running.write_text(json.dumps({"url": server.url}), encoding="utf-8")
                open_page(server.url)
                app.run(server)
            finally:
                running.unlink(missing_ok=True)
                server.stop()
        finally:
            app.session.close()
    return 0


def main(argv):
    data_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PhotoMap"
    data_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(data_dir / LOG_NAME, maxBytes=1_000_000,
                                                   backupCount=1, encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        return _run(argv, data_dir)
    except Exception as error:
        log.exception("PhotoMap failed")
        show_error(f"PhotoMap cannot run: {error}\n\nDetails: {data_dir / LOG_NAME}")
        return 1
    finally:
        root.removeHandler(handler)
        handler.close()
