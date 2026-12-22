import http.client
import json
import socket
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import urlsplit

from helpers import TempDirCase, make_photo
from browser import scan
from browser.server import Server, Session

T0 = datetime(2025, 8, 1, 10, 0, 0)


class FakeApp:
    def __init__(self, session):
        self.session = session
        self.picked = 0
        self.opened = []
        self.quits = 0
        self.wakes = 0
        self.choosing = False

    def pick_folder(self):
        self.picked += 1

    def open_folder(self, path):
        self.opened.append(path)

    def quit(self):
        self.quits += 1
        return not self.choosing

    def wake(self):
        self.wakes += 1


class ChangingApp(FakeApp):
    """The folder changes just after a request took the old session."""

    def __init__(self, old, new):
        self.sessions = [old, new]
        super().__init__(new)

    @property
    def session(self):
        return self.sessions.pop(0) if len(self.sessions) > 1 else self.sessions[0]

    @session.setter
    def session(self, value):
        pass


class ServerCase(TempDirCase):
    def setUp(self):
        super().setUp()
        self.root = self.dir / "album"
        self.odd = "Žusterna #1 & 100%"
        make_photo(self.root / self.odd / "a&b #2 %41.jpg", 45.5, 13.5, T0)
        make_photo(self.root / self.odd / "near.jpg", taken=T0 + timedelta(minutes=5))
        make_photo(self.root / "old" / "x.jpg", 46.0, 14.5, T0 - timedelta(days=400))
        make_photo(self.root / "old" / "nowhere.jpg")
        self.session = self.new_session()
        self.check()
        self.app = FakeApp(self.session)
        self.server = Server(self.app)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.port = urlsplit(self.server.url).port
        response, _ = self.ask("GET", self.server.url.partition(str(self.port))[2], cookie=None)
        self.assertEqual((response.status, response.headers["Location"]), (303, "/"))
        self.set_cookie = response.headers["Set-Cookie"]
        self.cookie = self.set_cookie.partition(";")[0]

    def new_session(self):
        session = Session(str(self.root), self.dir / "data")
        self.addCleanup(session.close)
        return session

    def check(self, session=None):
        session = session or self.session
        session.start_check()
        end = time.monotonic() + 10
        while session.status()["state"] == "checking" and time.monotonic() < end:
            time.sleep(0.01)
        return session.status()

    def ask(self, method, url, body=None, cookie="own", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        if cookie:
            headers["Cookie"] = self.cookie if cookie == "own" else cookie
        connection.request(method, url, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response, response.read()

    def get_json(self, method, url, body=None):
        if url in ("/api/details", "/api/view"):
            body = {"folder": self.session.tag, **body}
        response, data = self.ask(method, url, body)
        self.assertEqual(response.status, 200)
        return json.loads(data)


class AccessTests(ServerCase):
    def test_every_route_needs_the_key(self):
        photo = self.session.index.points()[0][0]
        routes = [("GET", url) for url in ("/", "/web/map.js", "/api/status", "/api/photos",
                                           f"/preview/{photo}", f"/photo/{photo}", "/?key=wrong")]
        routes += [("POST", "/api/" + name) for name in
                   ("details", "check", "pick-folder", "open", "view", "quit")]
        for method, url in routes:
            for cookie in (None, f"photomap_{self.port}=wrong"):
                with self.subTest(url=url, cookie=cookie):
                    self.assertEqual(self.ask(method, url, {}, cookie)[0].status, 403)

    def test_cookie_is_protected(self):
        self.assertIn("HttpOnly", self.set_cookie)
        self.assertIn("SameSite=Strict", self.set_cookie)

    def test_foreign_host_and_origin(self):
        self.assertEqual(self.ask("GET", "/api/status")[0].status, 200)
        self.assertEqual(self.ask("GET", "/api/status", Host="evil.example")[0].status, 403)
        self.assertEqual(self.ask("POST", "/api/check", {}, Origin="http://evil.example")[0].status, 403)
        own = f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.ask("POST", "/api/check", {}, Origin=own)[0].status, 204)

    def test_only_this_computer(self):
        self.assertEqual(self.server.address[0], "127.0.0.1")

    def test_no_way_out_of_the_web_folder(self):
        for url in ("/web/../server.py", "/web/%2e%2e/server.py", "/web/..%5cserver.py",
                    "/photo/999", "/photo/x", "/preview/../1", "/nothing"):
            with self.subTest(url):
                self.assertEqual(self.ask("GET", url)[0].status, 404)

    def test_accepted_requests_are_seen(self):
        self.server.seen.clear()
        self.ask("GET", "/api/status", cookie=None)
        self.assertFalse(self.server.seen.is_set())
        self.ask("GET", "/api/status")
        self.assertTrue(self.server.seen.is_set())


class ContentTests(ServerCase):
    def test_status(self):
        status = self.get_json("GET", "/api/status")
        expected = {"state": "idle", "located": 2, "borrowed": 1, "unlocated": 1, "damaged": 0,
                    "failed_folders": 0, "online": 0,
                    "folder": str(self.root), "view": None}
        self.assertEqual({key: status[key] for key in expected}, expected)

    def test_photos(self):
        answer = self.get_json("GET", "/api/photos")
        self.assertEqual(answer["version"], self.session.index.version)
        self.assertEqual(answer["folder"], self.session.tag)
        self.assertEqual(sorted(p[3] for p in answer["photos"]), [0, 0, 1])

    def test_details_order_and_names(self):
        ids = [p[0] for p in self.get_json("GET", "/api/photos")["photos"]]
        details = self.get_json("POST", "/api/details", {"ids": ids})
        self.assertEqual([(d["folder"], d["name"], d["approximate"]) for d in details],
                         [(self.odd, "a&b #2 %41.jpg", False), (self.odd, "near.jpg", True),
                          ("old", "x.jpg", False)])
        self.assertEqual(details[0]["taken"], "2025-08-01T10:00:00")

    def test_former_borrower_never_looks_real(self):
        near = next(p for p in self.session.index.all() if p.name == "near.jpg")
        self.session.index.remove([near.borrowed_from])
        self.session.index.update_borrowed({self.odd})
        detail, = self.get_json("POST", "/api/details", {"ids": [near.id]})
        self.assertTrue(detail["approximate"])

    def image_url(self, kind, photo):
        detail, = self.session.details([photo.id])
        return f"/{kind}/{photo.id}?v={detail['v']}"

    def test_images_with_odd_names(self):
        photo = next(p for p in self.session.index.all() if p.folder == self.odd)
        response, data = self.ask("GET", self.image_url("photo", photo))
        self.assertEqual((response.status, response.headers["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(data, (self.root / photo.folder / photo.name).read_bytes())
        self.assertEqual(self.ask("GET", self.image_url("preview", photo))[0].status, 200)

    def test_vanished_photo_is_404(self):
        photo = self.session.index.all()[0]
        (self.root / photo.folder / photo.name).unlink()
        for kind in ("photo", "preview"):
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.ask("GET", self.image_url(kind, photo))[0].status, 404)

    def test_image_of_a_photo_changed_meanwhile_is_shown(self):
        photo = self.session.index.all()[0]
        url = self.image_url("photo", photo)
        make_photo(self.root / photo.folder / photo.name, 45.5, 13.5, T0, size=(80, 80))
        self.check()
        self.assertEqual(self.ask("GET", url)[0].status, 200)

    def test_actions(self):
        self.assertEqual(self.ask("POST", "/api/pick-folder", {})[0].status, 204)
        self.assertEqual(self.ask("POST", "/api/open", {"folder": "C:\\x"})[0].status, 204)
        self.assertEqual(self.ask("POST", "/api/quit", {})[0].status, 204)
        self.assertEqual((self.app.picked, self.app.opened, self.app.quits), (1, ["C:\\x"], 1))
        self.wait_for_wake()

    def wait_for_wake(self):
        """The program is woken after the answer has been sent."""
        end = time.monotonic() + 5
        while self.app.wakes < 1 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(self.app.wakes, 1)

    def test_quit_while_choosing_a_folder(self):
        self.app.choosing = True
        response, data = self.ask("POST", "/api/quit", {})
        self.assertEqual((response.status, json.loads(data)), (202, {"choosing": True}))
        self.assertEqual(self.app.quits, 1)
        self.wait_for_wake()

    def test_bad_body_is_400(self):
        tag = self.session.tag
        for url, body in (("details", {"folder": tag}), ("details", {"folder": tag, "ids": "x"}),
                          ("view", {"folder": tag, "lat": "x"}), ("open", {"folder": 5}),
                          ("details", []), ("details", {"ids": [1]}), ("view", {"folder": 5})):
            with self.subTest(url=url, body=body):
                self.assertEqual(self.ask("POST", "/api/" + url, body)[0].status, 400)

    def test_view_survives_a_new_session(self):
        view = {"lat": 45.5, "lon": 13.5, "zoom": 9}
        self.assertEqual(self.ask("POST", "/api/view", {"folder": self.session.tag, **view})[0].status,
                         204)
        self.session.close()
        self.assertEqual(self.new_session().status()["view"], view)


class PageLineTests(ServerCase):
    """The connection that shows that a page is open, also when its tab sleeps."""

    def open_line(self, cookie=None):
        line = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(line.close)
        line.sendall((f"GET /api/page HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                      "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                      "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                      f"Cookie: {cookie or self.cookie}\r\n\r\n").encode())
        answer = b""
        while b"\r\n\r\n" not in answer:
            answer += line.recv(1000)
        return line, answer.decode()

    def wait_for_pages(self, count):
        end = time.monotonic() + 5
        while self.server.open_pages != count and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(self.server.open_pages, count)

    def test_open_pages_are_counted(self):
        first, answer = self.open_line()
        self.assertTrue(answer.startswith("HTTP/1.1 101 "), answer)
        self.assertIn("Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", answer)  # RFC 6455
        second, _ = self.open_line()
        self.wait_for_pages(2)
        first.close()
        self.wait_for_pages(1)
        second.sendall(b"\x88\x82\0\0\0\0\x03\xe9")     # the browser says goodbye
        self.wait_for_pages(0)

    def test_needs_the_key_and_a_websocket(self):
        self.assertIn(" 403 ", self.open_line(f"photomap_{self.port}=wrong")[1])
        self.assertEqual(self.ask("GET", "/api/page")[0].status, 400)
        self.assertEqual(self.server.open_pages, 0)


class FolderChangeTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.old = self.session
        make_photo(self.dir / "other" / "b.jpg", 46.0, 14.5)
        self.new = Session(str(self.dir / "other"), self.dir / "data")
        self.addCleanup(self.new.close)
        self.check(self.new)

    def test_request_during_the_change_is_answered(self):
        self.old.close()
        for url, key, expected in (("/api/status", "folder", self.new.root),
                                   ("/api/photos", "version", self.new.index.version)):
            with self.subTest(url):
                self.server._http.app = ChangingApp(self.old, self.new)
                self.assertEqual(self.get_json("GET", url)[key], expected)

    def test_old_page_never_gets_a_photo_of_the_new_folder(self):
        id = self.new.index.all()[0].id
        old, = self.old.details([id])
        new, = self.new.details([id])
        self.app.session = self.new
        for kind in ("photo", "preview"):
            self.assertEqual(self.ask("GET", f"/{kind}/{id}?v={old['v']}")[0].status, 404)
            self.assertEqual(self.ask("GET", f"/{kind}/{id}")[0].status, 404)
            self.assertEqual(self.ask("GET", f"/{kind}/{id}?v={new['v']}")[0].status, 200)

    def test_old_page_cannot_ask_or_save_in_the_new_folder(self):
        self.assertNotEqual(self.old.tag, self.new.tag)
        self.app.session = self.new
        id = self.new.index.all()[0].id
        view = {"lat": 45.5, "lon": 13.5, "zoom": 9}
        response, _ = self.ask("POST", "/api/details", {"folder": self.old.tag, "ids": [id]})
        self.assertEqual(response.status, 409)
        response, _ = self.ask("POST", "/api/view", {"folder": self.old.tag, **view})
        self.assertEqual(response.status, 409)
        self.assertIsNone(self.new.status()["view"])
        self.assertIsNone(self.old.status()["view"])
        details = self.get_json("POST", "/api/details", {"folder": self.new.tag, "ids": [id]})
        self.assertEqual([d["name"] for d in details], ["b.jpg"])

    def test_tag_is_checked_against_the_session_that_answers(self):
        id = self.new.index.all()[0].id
        self.old.close()
        self.server._http.app = ChangingApp(self.old, self.new)
        response, _ = self.ask("POST", "/api/details", {"folder": self.old.tag, "ids": [id]})
        self.assertEqual(response.status, 409)
        self.server._http.app = ChangingApp(self.old, self.new)
        details = self.get_json("POST", "/api/details", {"folder": self.new.tag, "ids": [id]})
        self.assertEqual(len(details), 1)


class SessionTests(ServerCase):
    def test_offline_folder_keeps_photos(self):
        self.root.rename(self.dir / "elsewhere")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.check()["state"], "offline")
        self.assertEqual(len(self.get_json("GET", "/api/photos")["photos"]), 3)

    def test_failed_check_is_reported(self):
        with mock.patch.object(scan, "update", side_effect=ValueError("boom")), \
                self.assertLogs(level="ERROR"):
            status = self.check()
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["log"], str(self.dir / "data" / "photomap.log"))

    def test_second_check_is_ignored_and_close_waits(self):
        started, calls = threading.Event(), []

        def slow(root, index, progress, stop, on_dropped):
            calls.append(1)
            started.set()
            stop.wait(10)
            return scan.Result(0, 0, 0, 0, 0, 0, 0)

        with mock.patch.object(scan, "update", slow):
            self.session.start_check()
            self.assertTrue(started.wait(5))
            self.session.start_check()
            self.session.close()
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
