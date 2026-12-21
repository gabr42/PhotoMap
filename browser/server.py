"""The web server behind the map page. Only for this computer, only with the key."""
import json
import logging
import math
import os
import secrets
import threading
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
        path = database_path(data_dir, root)
        self.index = Index(path)
        self.previews = Previews(Path(data_dir) / "previews" / path.stem)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._state = "idle"
        self._progress = (0, 0)
        self._skipped = (0, 0)      # folders that failed, photos only in the cloud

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
                "version": self.index.version, "folder": self.root,
                "view": json.loads(view) if view else None}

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
                 "approximate": p.location is None, "v": str(p.mtime_ns)} for p in photos]

    def image(self, id, small):
        """Returns (data, content type), or None if there is no such readable photo."""
        photo = self.index.get(id)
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
        session = self.app.session
        if path == "/api/status":
            self._send_json(session.status())
        elif path == "/api/photos":
            version = session.index.version     # read first: at worst the page loads once more
            photos = [(id, lat, lon, int(near)) for id, lat, lon, near in session.index.points()]
            self._send_json({"version": version, "photos": photos})
        elif path.startswith(("/preview/", "/photo/")):
            _, kind, id = path.split("/", 2)
            image = session.image(int(id), kind == "preview") if id.isascii() and id.isdigit() \
                and len(id) < 19 else None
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
        except (BadRequest, ValueError) as error:
            self.close_connection = True
            self._send(400, str(error).encode())

    def _post(self, path, body):
        session = self.app.session
        if path == "/api/details":
            ids = body.get("ids")
            if not isinstance(ids, list) or not all(type(id) is int for id in ids):
                raise BadRequest("ids")
            self._send_json(session.details(ids))
            return
        if path == "/api/check":
            session.start_check()
        elif path == "/api/pick-folder":
            self.app.pick_folder()
        elif path == "/api/open":
            if not isinstance(body.get("folder"), str):
                raise BadRequest("folder")
            self.app.open_folder(body["folder"])
        elif path == "/api/view":
            view = {name: _number(body, name) for name in ("lat", "lon", "zoom")}
            session.index.set_setting("view", json.dumps(view))
        else:
            self._send(404)
            return
        self._send(204)


class _HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False     # on Windows it would let another program take the port
    daemon_threads = True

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

    def start(self):
        self._thread.start()

    def stop(self):
        self._http.shutdown()
        self._http.server_close()
