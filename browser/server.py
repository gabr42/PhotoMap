"""The web server behind the map page. Only for this computer, only with the key."""
import base64
import hashlib
import json
import logging
import math
import os
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from browser import scan
from browser.index import Index, database_path
from browser.previews import Previews

WEB_DIR = Path(__file__).resolve().parent / "web"
TILE_HOST = "https://tile.openstreetmap.org"
MAX_BODY = 10_000_000
LOG_NAME = "photomap.log"
WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"     # RFC 6455
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".png": "image/png"}
HEADERS = {
    # OpenStreetMap refuses requests without a referrer
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": f"default-src 'self'; img-src 'self' data: {TILE_HOST};"
                               " frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}
log = logging.getLogger(__name__)


class Session:
    """One open photo folder: its index, previews and background check."""

    def __init__(self, root, data_dir):
        self.root = root
        self._log_path = str(Path(data_dir) / LOG_NAME)
        path = database_path(data_dir, root)
        self._tag = path.stem[:12] + "-"    # ids repeat between folders, this does not
        self.index = Index(path)
        self.previews = Previews(Path(data_dir) / "previews" / path.stem)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._state = "idle"
        self._progress = (0, 0)
        self._skipped = (0, 0)      # folders that failed, photos only in the cloud

    @property
    def tag(self):
        """Names the folder in requests of a page, so a page of the folder before is refused."""
        return self._tag

    def start_check(self):
        with self._lock:
            if self._state == "checking" or self._stop.is_set():
                return
            self._state = "checking"
            self._progress = (0, 0)
            self._thread = threading.Thread(target=self._check, name="check")
            self._thread.start()

    def _check(self):
        state = "failed"
        try:
            result = scan.update(self.root, self.index, self._set_progress, self._stop,
                                 self.previews.drop)
            self._skipped = result.failed_folders, result.online
            state = "idle"
        except scan.RootUnavailable as error:
            log.warning("%s", error)
            state = "offline"
        except Exception:
            log.exception("Checking %s failed", self.root)
        finally:
            self._state = state

    def _set_progress(self, done, total):
        self._progress = done, total

    @property
    def checking(self):
        return self._state == "checking"

    def status(self):
        state = self._state     # before the counts, so that "idle" comes with final numbers
        done, total = self._progress
        view = self.index.get_setting("view")
        return {"state": state, "done": done, "total": total, **self.index.counts(),
                "failed_folders": self._skipped[0], "online": self._skipped[1],
                "version": self.index.version, "folder": self.root, "log": self._log_path,
                "view": json.loads(view) if view else None}

    def points(self):
        version = self.index.version    # read first: at worst the page loads once more
        return {"version": version, "folder": self._tag,
                "photos": [(id, lat, lon, int(near)) for id, lat, lon, near in self.index.points()]}

    def details(self, ids):
        photos = self.index.get_many(ids)
        latest = {}
        for photo in photos:
            latest[photo.folder] = max(latest.get(photo.folder, datetime.min),
                                       photo.taken or datetime.min)
        photos.sort(key=lambda p: (p.taken or datetime.max, p.name))
        photos.sort(key=lambda p: (latest[p.folder], p.folder), reverse=True)
        return [{"id": p.id, "folder": p.folder, "name": p.name,
                 "taken": p.taken.isoformat() if p.taken else None,
                 "approximate": p.location is None, "v": f"{self._tag}{p.mtime_ns}"} for p in photos]

    def image(self, id, v, small):
        """Returns (data, content type), or None if there is no such readable photo.

        v comes from details(). A page of another folder has another one and gets nothing.
        """
        photo = self.index.get(id) if v.startswith(self._tag) else None
        if photo is None:
            return None
        path = os.path.join(self.root, photo.folder, photo.name)
        try:
            if small:
                return self.previews.preview(photo, path), "image/jpeg"
            return self.previews.full(photo, path)
        except Exception as error:  # damaged photos fail in many ways
            log.warning("Cannot show %s: %s", path, error)
            return None

    def close(self):
        self._stop.set()
        with self._lock:
            thread = self._thread
        if thread:
            thread.join()
        self.index.close()


class Conflict(Exception):
    """The request is for another folder than the open one."""


class BadRequest(Exception):
    pass


def _number(body, name):
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BadRequest(name)
    return value


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    @property
    def app(self):
        return self.server.app

    def log_message(self, *args):
        pass

    def _send(self, status, data=b"", content_type="text/plain; charset=utf-8", **headers):
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        headers.setdefault("Cache_Control", "no-store")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        if status != 204:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if status != 204:
            self.wfile.write(data)

    def _send_json(self, value):
        self._send(200, json.dumps(value).encode(), "application/json")

    def _key_fits(self, key):
        return secrets.compare_digest(key.encode(), self.server.key.encode())

    def _allowed(self):
        own = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != own:
            return False
        if self.headers.get("Origin", f"http://{own}") != f"http://{own}":
            return False
        for cookie in self.headers.get("Cookie", "").split(";"):
            name, _, value = cookie.strip().partition("=")
            if name == self.server.cookie_name and self._key_fits(value):
                return True
        return False

    def _ask_session(self, question):
        session = self.app.session
        try:
            return question(session)
        except Exception:
            if session is self.app.session:
                raise
            return question(self.app.session)   # the folder was changed and the old one closed

    def _wait_for_page_end(self):
        """Holds a WebSocket. It ends with the page, but not when the browser puts a tab to sleep."""
        key = self.headers.get("Sec-WebSocket-Key")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            self._send(400)
            return
        self.close_connection = True
        accept = base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest()).decode()
        with self.server.page_open():
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.connection.settimeout(None)
            self.rfile.read(1)      # the page sends nothing, so this is its goodbye or the end

    def do_GET(self):
        url = urlsplit(self.path)
        key = parse_qs(url.query).get("key")
        if url.path == "/" and key and self.headers.get("Host") == \
                f"127.0.0.1:{self.server.server_port}" and self._key_fits(key[0]):
            self.server.seen.set()
            self._send(303, Location="/", Set_Cookie=f"{self.server.cookie_name}={self.server.key};"
                                                     " Path=/; HttpOnly; SameSite=Strict")
            return
        if key or not self._allowed():
            self._send(403, b"Start PhotoMap to open this page.")
            return
        self.server.seen.set()
        path = unquote(url.path)
        if path == "/api/status":
            self._send_json(self._ask_session(lambda session: session.status()))
        elif path == "/api/photos":
            self._send_json(self._ask_session(lambda session: session.points()))
        elif path == "/api/page":
            self._wait_for_page_end()
        elif path.startswith(("/preview/", "/photo/")):
            _, kind, id = path.split("/", 2)
            v = parse_qs(url.query).get("v", [""])[0]
            image = self._ask_session(lambda session: session.image(int(id), v, kind == "preview")) \
                if id.isascii() and id.isdigit() and len(id) < 19 else None
            if image:
                self._send(200, *image, Cache_Control="private, max-age=31536000, immutable")
            else:
                self._send(404)
        else:
            name = "index.html" if path == "/" else path.removeprefix("/web/")
            file = self.server.web_files.get(name)
            if file and (path == "/" or path.startswith("/web/")):
                self._send(200, file.read_bytes(), CONTENT_TYPES[file.suffix], Cache_Control="no-cache")
            else:
                self._send(404)

    def do_POST(self):
        if not self._allowed():
            self.close_connection = True    # the body was not read
            self._send(403)
            return
        self.server.seen.set()
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                raise BadRequest("length")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise BadRequest("body")
            self._post(self.path, body)
        except Conflict:
            self._send(409, b"Another folder is open.")
        except (BadRequest, ValueError) as error:
            self.close_connection = True
            self._send(400, str(error).encode())

    def _ask_folder(self, body, question):
        """Asks the open folder, if it is the one the page shows (from /api/photos)."""
        tag = body.get("folder")
        if not isinstance(tag, str):
            raise BadRequest("folder")

        def ask(session):
            if tag != session.tag:
                raise Conflict()
            return question(session)

        return self._ask_session(ask)

    def _post(self, path, body):
        if path == "/api/details":
            ids = body.get("ids")
            if not isinstance(ids, list) or not all(type(id) is int for id in ids):
                raise BadRequest("ids")
            self._send_json(self._ask_folder(body, lambda session: session.details(ids)))
            return
        if path == "/api/check":
            self.app.session.start_check()
        elif path == "/api/pick-folder":
            self.app.pick_folder()
        elif path == "/api/open":
            if not isinstance(body.get("folder"), str):
                raise BadRequest("folder")
            self.app.open_folder(body["folder"])
        elif path == "/api/quit":
            if self.app.quit():
                self._send(204)
            else:
                self._send(202, json.dumps({"choosing": True}).encode(), "application/json")
            self.app.wake()     # after the answer: the program may end at once
            return
        elif path == "/api/view":
            view = {name: _number(body, name) for name in ("lat", "lon", "zoom")}
            self._ask_folder(body, lambda session: session.index.set_setting("view", json.dumps(view)))
        else:
            self._send(404)
            return
        self._send(204)


class _HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False     # on Windows it would let another program take the port
    daemon_threads = True

    def __init__(self, *args):
        super().__init__(*args)
        self.open_pages = 0
        self._pages_lock = threading.Lock()

    @contextmanager
    def page_open(self):
        with self._pages_lock:
            self.open_pages += 1
        try:
            yield
        finally:
            with self._pages_lock:
                self.open_pages -= 1

    def handle_error(self, request, client_address):
        log.debug("Request failed", exc_info=True)   # mostly pages closed while loading


class Server:
    def __init__(self, app):
        self._http = _HTTPServer(("127.0.0.1", 0), _Handler)
        self._http.app = app
        self._http.key = secrets.token_urlsafe(32)
        self._http.cookie_name = f"photomap_{self._http.server_port}"
        self._http.seen = self.seen = threading.Event()
        self._http.web_files = {f.relative_to(WEB_DIR).as_posix(): f
                                for f in WEB_DIR.rglob("*") if f.suffix in CONTENT_TYPES}
        self.address = self._http.server_address
        self.url = f"http://127.0.0.1:{self._http.server_port}/?key={self._http.key}"
        self._thread = threading.Thread(target=self._http.serve_forever, args=(0.05,),
                                        name="server", daemon=True)

    @property
    def open_pages(self):
        return self._http.open_pages

    def start(self):
        self._thread.start()

    def stop(self):
        self._http.shutdown()
        self._http.server_close()
