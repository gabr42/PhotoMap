import contextlib
import http.cookiejar
import json
import os
import socket
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from helpers import TempDirCase, make_photo
from browser import app


class IdleTimerTests(unittest.TestCase):
    def test_exits_after_quiet_ticks(self):
        timer = app.IdleTimer(30)
        self.assertEqual([timer.tick(False, False) for _ in range(30)], [False] * 29 + [True])

    def test_request_restarts_the_count(self):
        timer = app.IdleTimer(3)
        seen = [False, False, True, False, False, False]
        self.assertEqual([timer.tick(s, False) for s in seen], [False] * 5 + [True])

    def test_never_exits_while_checking(self):
        timer = app.IdleTimer(2)
        self.assertFalse(any(timer.tick(False, True) for _ in range(10)))


class AppCase(TempDirCase):
    def setUp(self):
        super().setUp()
        self.data = self.dir / "PhotoMap"
        self.album = self.dir / "album"
        self.other = self.dir / "other"
        make_photo(self.album / "a.jpg", 45.5, 13.5)
        make_photo(self.other / "b.jpg", 46.0, 14.5)
        self.pages, self.errors, self.answers = [], [], []
        for patch in (mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.dir)}),
                      mock.patch.object(app, "TICK_SECONDS", 0.02),
                      mock.patch.object(app, "open_page", self.pages.append),
                      mock.patch.object(app, "show_error", self.errors.append),
                      mock.patch.object(app, "ask_folder", lambda first: self.answers.pop(0))):
            patch.start()
            self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def running(self, *argv):
        """Runs the program, keeps it busy with requests, and lets it exit at the end."""
        result = []
        thread = threading.Thread(target=lambda: result.append(app.main(list(argv))))
        before = len(self.pages)
        thread.start()
        self.wait(lambda: len(self.pages) > before)
        page = Page(self.pages[-1])
        try:
            yield page
        finally:
            page.close()
            thread.join(10)
        self.assertEqual(result, [0])

    def wait(self, condition):
        end = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), end, "timeout")
            time.sleep(0.01)


class Page:
    """Polls the program like an open page."""

    def __init__(self, url):
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))
        self.opener.open(url, timeout=5).close()
        self.base = url.split("/?")[0]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.poll)
        self.thread.start()

    def poll(self):
        while not self.stop.wait(0.05):
            try:
                self.status()
            except OSError:     # the program has ended
                return

    def status(self):
        with self.opener.open(self.base + "/api/status", timeout=5) as response:
            return json.load(response)

    def post(self, name, body):
        self.opener.open(self.base + "/api/" + name, json.dumps(body).encode(), timeout=5).close()

    def close(self):
        self.stop.set()
        self.thread.join()


class MainTests(AppCase):
    def test_folder_argument_is_remembered(self):
        with self.running(str(self.album) + '"') as page:   # "C:\folder\" leaves a stray quote
            self.assertEqual(page.status()["folder"], str(self.album))
            self.wait(lambda: page.status()["located"] == 1)
        with self.running() as page:
            self.assertEqual(page.status()["folder"], str(self.album))
        self.assertEqual(self.errors, [])
        self.assertFalse((self.data / "running.json").exists())

    def test_first_start_asks_and_cancel_ends(self):
        self.answers = [None]
        self.assertEqual(app.main([]), 0)
        self.answers = [str(self.album)]
        with self.running() as page:
            self.assertEqual(page.status()["folder"], str(self.album))
        self.assertEqual(self.answers, [])

    def test_wrong_folder_argument(self):
        self.assertEqual(app.main([str(self.dir / "missing")]), 1)
        self.assertIn("missing", self.errors[0])

    def test_offline_known_folder_still_opens(self):
        with self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
        self.album.rename(self.dir / "elsewhere")
        with self.running() as page:
            self.wait(lambda: page.status()["state"] == "offline")
            self.assertEqual(page.status()["located"], 1)

    def test_second_start_uses_the_running_one(self):
        with self.running(str(self.album)) as page:
            self.assertEqual(app.main([]), 0)
            self.assertEqual(self.pages, [self.pages[0]] * 2)
            self.assertEqual(app.main([str(self.other)]), 0)
            self.wait(lambda: page.status()["folder"] == str(self.other))

    def test_known_folder_opens_without_waiting_for_the_network(self):
        with self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
        real = os.path.isdir

        def isdir(path):
            self.assertNotEqual(str(path), str(self.album), "slow when offline")
            return real(path)

        with mock.patch.object(os.path, "isdir", isdir):
            with self.running() as page:
                self.assertEqual(page.status()["folder"], str(self.album))

    def test_second_start_while_choosing_a_folder_ends_quietly(self):
        choosing, chosen = threading.Event(), threading.Event()

        def ask(first):
            choosing.set()
            chosen.wait(10)
            return None

        with mock.patch.object(app, "ask_folder", ask), mock.patch.object(app, "START_TIMEOUT", 0.5):
            first = threading.Thread(target=app.main, args=([],))
            first.start()
            choosing.wait(5)
            code = app.main([])
            chosen.set()
            first.join()
        self.assertEqual((code, self.errors, self.pages), (0, [], []))
        self.assertFalse((self.data / "running.json").exists())

    def test_whole_drive_as_argument(self):
        for text in ("D:", 'D:"', "D:\\", 'D:\\"'):
            self.assertEqual(app.folder_argument(text), "D:\\")
        self.assertEqual(app.folder_argument('D:\\Photos\\"'), "D:\\Photos")

    def test_stale_running_file_is_ignored(self):
        self.data.mkdir()
        (self.data / "running.json").write_text('{"url": "http://127.0.0.1:9/?key=x"}')
        with self.running(str(self.album)) as page:
            self.assertEqual(page.status()["folder"], str(self.album))

    def test_damaged_settings_are_ignored(self):
        self.data.mkdir()
        (self.data / "settings.json").write_text("{")
        self.answers = [str(self.album)]
        with self.running() as page:
            self.assertEqual(page.status()["folder"], str(self.album))

    def test_sleeping_page_keeps_the_program_running(self):
        with self.running(str(self.album)) as page:
            cookie = next(iter(page.cookies))
            host = page.base.removeprefix("http://")
            line = socket.create_connection(host.split(":"), timeout=5)
            self.addCleanup(line.close)
            line.sendall((f"GET /api/page HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: eA==\r\n"
                          f"Cookie: {cookie.name}={cookie.value}\r\n\r\n").encode())
            page.close()    # no more questions
            time.sleep(app.QUIET_TICKS * app.TICK_SECONDS * 3)
            self.assertEqual(page.status()["folder"], str(self.album))
            line.close()

    def test_folder_button(self):
        self.answers = [str(self.other), None]
        with self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
            page.post("pick-folder", {})
            self.wait(lambda: page.status()["folder"] == str(self.other))
            page.post("pick-folder", {})
            self.wait(lambda: not self.answers)
            self.assertEqual(page.status()["folder"], str(self.other))
        self.assertEqual(len(list(self.data.glob("*.sqlite"))), 2)

    def test_quit_button_ends_at_once(self):
        with self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
            page.post("quit", {})
            self.wait(lambda: not (self.data / "running.json").exists())   # while the page still asks
            with self.assertRaises(OSError):
                page.status()

    def test_quit_from_the_command_line(self):
        self.assertEqual(app.main(["--quit"]), 0)     # nothing runs: nothing to do
        with self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
            self.assertEqual(app.main(["--quit"]), 0)
            self.assertFalse((self.data / "running.json").exists())  # returns when it has ended
        self.assertEqual(self.errors, [])

    def test_quit_during_the_folder_dialog_ends_when_it_closes(self):
        in_dialog, close_dialog = threading.Event(), threading.Event()

        def dialog(first):
            in_dialog.set()
            close_dialog.wait(10)
            return str(self.other)

        with mock.patch.object(app, "ask_folder", dialog), self.running(str(self.album)) as page:
            self.wait(lambda: page.status()["located"] == 1)
            page.post("pick-folder", {})
            self.assertTrue(in_dialog.wait(10))
            self.assertEqual(app.main(["--quit"]), 1)
            self.assertIn("folder window", self.errors[0])
            self.assertEqual(page.status()["folder"], str(self.album))  # still running
            close_dialog.set()
            self.wait(lambda: not (self.data / "running.json").exists())
        settings = json.loads((self.data / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["folder"], str(self.album))       # the chosen folder is not opened
        self.assertEqual(len(list(self.data.glob("*.sqlite"))), 1)

    def test_quit_while_choosing_a_folder_is_explained(self):
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "running.json").write_text('{"url": null}')
        self.assertEqual(app.main(["--quit"]), 0)     # left over: nothing runs
        lock = app._lock_file(self.data / "lock")    # as the copy that shows the dialog
        self.addCleanup(lock.close)
        self.assertEqual(app.main(["--quit"]), 1)
        self.assertIn("folder", self.errors[0])

    def test_start_failure_is_shown(self):
        with mock.patch.object(app, "Session", side_effect=OSError("disk full")):
            self.assertEqual(app.main([str(self.album)]), 1)
        self.assertIn("disk full", self.errors[0])
        self.assertIn("disk full", (self.data / "photomap.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
