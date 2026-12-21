# PhotoMap Browser Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Windows program that shows all geotagged photos of a folder tree on a clustered map in the browser, from a database that updates itself.

**Architecture:** A Python process keeps one SQLite index per photo folder, updates it in a background thread, and serves a Leaflet page and the photos on 127.0.0.1. The main thread owns the folder dialog and the exit timer.

**Tech Stack:** Python 3.15, Pillow, pillow-heif, stdlib `sqlite3`/`http.server`/`tkinter`, Leaflet 1.9.4, Leaflet.markercluster 1.5.3 (2.0.0 is a new ES-module rewrite; not used), PyInstaller 6.22.

**Spec:** `docs/superpowers/specs/2026-12-21-photomap-browser-design.md`

## Global Constraints

- Photo folders are only read. All files go to `%LOCALAPPDATA%\PhotoMap`.
- Extensions: `photomap.EXTENSIONS` (.jpg .jpeg .heic .heif).
- `photomap.cmd`, `_map_.png` output and the existing 15 tests stay unchanged and passing.
- Server binds 127.0.0.1 only; every request needs the key; photos are addressed by id, never by path.
- Borrowing: same folder, at most 15 minutes (inclusive), only from real GPS.
- No new runtime dependencies. PyInstaller goes in `requirements-build.txt`.
- Tests use `unittest`, temporary folders and generated photos; never the real album, never the network.
- Test command (all tasks): `.venv\Scripts\python -m unittest discover tests`
- Work on branch `browser`; one commit per task.

## Review Focus

1. The main folder lists as empty although the index has photos (share not really mounted): keep everything and say so. (Task 3)
2. Photo is a panorama above Pillow's size limit: still indexed and previewed. (Tasks 1, 4)
3. Folder or file names with `<`, `&`, `#`, `%` or Slovenian letters: shown literally, photo opens. (Tasks 5, 6)
4. Computer sleeps with the page open: the program is still running after waking. (Task 7)
5. Page left open after the program has exited: it says "PhotoMap is not running", not a silently dead map. (Task 6)

## Files

| File | Responsibility |
|---|---|
| `photomap.py` (modify) | gains `read_photo` |
| `browser/__init__.py` | raises `Image.MAX_IMAGE_PIXELS` to 1,000,000,000 |
| `browser/index.py` | SQLite index |
| `browser/borrow.py` | borrowed locations, pure function |
| `browser/scan.py` | folder listing and incremental update |
| `browser/previews.py` | previews and HEIC conversion |
| `browser/server.py` | HTTP |
| `browser/app.py` | start, folder choice, single instance, exit |
| `browser/web/` | `index.html`, `map.js`, `map.css`, `vendor/` |
| `photomap_browser.py`, `photomap-browser.cmd` | entry point; run from source |
| `build.cmd`, `requirements-build.txt`, `licences/` | packaging |
| `tests/helpers.py`, `tests/make_demo.py`, `tests/test_*.py` | tests and demo album |

---

### Task 1: Read location and capture time together

**Files:** Modify `photomap.py`; create `browser/__init__.py`, `tests/helpers.py`, `tests/test_read_photo.py`

**Interfaces - Produces:**
- `photomap.PhotoInfo(NamedTuple)`: `taken: datetime | None`, `location: tuple[float, float] | None`
- `photomap.read_photo(path) -> PhotoInfo`. Raises `photomap.CannotOpen(Exception)` when the file could not be opened or read, any other exception when it is damaged.
- `photomap.read_location(path)` keeps its behaviour and shares the GPS code.
- `helpers.make_photo(path, lat=None, lon=None, taken=None, fmt="JPEG", size=(64, 64), orientation=None)`

- [ ] **Step 1: Failing tests**
  - `test_time_and_location`, JPEG and HEIF: taken `2025-08-01 10:20:30`, location to 4 decimals
  - `test_bad_time_is_none`: `0000:00:00 00:00:00`, blanks and a missing tag give `taken is None`
  - `test_missing_file_is_cannot_open`; `test_network_error_while_reading_is_cannot_open` (mock raising `OSError(errno.EIO, "x")`)
  - `test_garbage_is_damaged`: random bytes in `x.jpg` raise something other than `CannotOpen`
  - `test_huge_panorama`: with `browser` imported, `PIL.Image.MAX_IMAGE_PIXELS == 1_000_000_000`
- [ ] **Step 2: Run, expect FAIL** (`read_photo` missing)
- [ ] **Step 3: Implement.** Time is tag 0x9003 in Exif IFD 0x8769, no other tag. An `OSError` with `errno` set is `CannotOpen`; Pillow's own errors have `errno` None.
- [ ] **Step 4: Run all tests, expect PASS**, including the 15 old ones
- [ ] **Step 5: Commit** `feat: read capture time with location`

### Task 2: Index and borrowed locations

**Files:** Create `browser/index.py`, `browser/borrow.py`, `tests/test_index.py`, `tests/test_borrow.py`

**Interfaces - Produces:**
- `borrow.LIMIT = timedelta(minutes=15)`
- `borrow.borrow(photos: list[tuple[int, datetime | None, tuple | None]]) -> dict[int, int]`: borrower id -> lender id
- `index.FileInfo(NamedTuple)`: `folder: str` (relative, `""` for the main folder), `name: str`, `size: int`, `mtime_ns: int`
- `index.Photo(NamedTuple)`: `id, folder, name, size, mtime_ns, taken, state, location, borrowed_from`; `state` is `"gps" | "none" | "damaged" | "retry"`
- `index.database_path(data_dir: Path, root: str) -> Path`: name from SHA-1 of the lower-case absolute path
- `class Index(path)`, usable from several threads (one connection and an `RLock`):
  `all() -> list[Photo]`, `get(id) -> Photo | None`, `get_many(ids) -> list[Photo]`,
  `store(file: FileInfo, state, taken, location)` (insert, or update keeping the id),
  `move(id, file: FileInfo)`, `remove(ids)`, `commit()`,
  `update_borrowed(folders: set[str])`, `points() -> list[tuple[id, lat, lon, approximate: bool]]`,
  `counts() -> dict` with `located, borrowed, unlocated, damaged`,
  `get_setting(key) -> str | None`, `set_setting(key, value)`, `version: int` (grows on every `commit`), `close()`

- [ ] **Step 1: Failing borrow tests**: exactly 15:00 borrows; 15:01 does not; nearest of two wins; on a tie the earlier wins; no time neither lends nor borrows; A(gps) 10:00, B 10:10, C 10:20 gives only B -> A
- [ ] **Step 2: Run, FAIL. Step 3: Implement** with a sorted list and `bisect`. **Step 4: PASS**
- [ ] **Step 5: Failing index tests**: data survives close and reopen; `store` on the same path keeps the id; ids of removed photos are never reused (`AUTOINCREMENT`); `update_borrowed` ignores photos in other folders, and clears a loan whose lender was removed; `points` marks borrowed ones approximate; `get_many` with 20,000 ids works; `counts`
- [ ] **Step 6: Run, FAIL. Step 7: Implement. Step 8: PASS**
- [ ] **Step 9: Commit** `feat: photo index with borrowed locations`

### Task 3: Incremental update

**Files:** Create `browser/scan.py`, `tests/test_scan.py`

**Interfaces:**
- Consumes: Task 1 `read_photo`, `CannotOpen`; Task 2 `Index`, `FileInfo`
- Produces:
  - `list_files(root) -> Listing(files: list[FileInfo], failed_folders: set[str])`; raises `RootUnavailable`
  - `update(root, index, progress, stop: threading.Event, on_dropped) -> Result(added, changed, moved, removed, read)`
  - `progress(done: int, total: int)`; `on_dropped(list[Photo])` receives old rows of removed and changed photos so previews can be deleted

- [ ] **Step 1: Failing tests**, counting `read_photo` calls through a mock wrapper
  - first run reads all, including subfolders; second run reads 0
  - added: reads 1; changed size or date: reads 1, same id; removed: gone, passed to `on_dropped`
  - moved to another folder with the same size and date: reads 0, same id, borrowing recalculated in both folders
  - two missing photos match one new file: not treated as a move, it is read
  - missing main folder: `RootUnavailable`, index unchanged
  - main folder lists no photos but the index has some: `RootUnavailable`, index unchanged
  - unlistable subfolder (mock `os.scandir` raising `PermissionError`): photos in it and below it are kept
  - `CannotOpen` gives state `retry` and is read again next time; damaged is not
  - a photo that had a location and changed, but now gives `CannotOpen`, keeps its old data and is read again next time
  - `stop` set after 250 of 600 photos: at least 200 are stored, and the next run reads only the rest
- [ ] **Step 2: Run, FAIL**
- [ ] **Step 3: Implement.** Listing goes level by level with 8 threads and `os.scandir` (size and date come with the listing); junctions and links to folders are not followed. Reading uses 8 threads; commit every 200 photos, with `update_borrowed` for the folders touched.
- [ ] **Step 4: PASS. Step 5: Commit** `feat: incremental folder update`

### Task 4: Previews

**Files:** Create `browser/previews.py`, `tests/test_previews.py`

**Interfaces - Produces:** `class Previews(cache_dir: Path)`:
`preview(photo: Photo, path: Path) -> bytes` (JPEG, longest side 320, cached as `<id>-<mtime_ns>.jpg`),
`full(photo, path) -> tuple[bytes, str]` (data and content type), `drop(photos: list[Photo])`

- [ ] **Step 1: Failing tests**: 4000x3000 gives 320x240; orientation 6 gives a portrait preview; the second call does not open the photo; a changed `mtime_ns` makes a new preview; `drop` deletes the file and ignores missing ones; `full` returns JPG bytes unchanged as `image/jpeg`; `full` of HEIC gives decodable JPEG; CMYK and 16-bit input still give a preview
- [ ] **Step 2: Run, FAIL. Step 3: Implement.** Use `Image.draft` for JPG speed, write through a `.part` file, at most 4 conversions at once. **Step 4: PASS**
- [ ] **Step 5: Commit** `feat: photo previews`

### Task 5: Web server

**Files:** Create `browser/server.py`, `tests/test_server.py`

**Interfaces:**
- Consumes: Tasks 2-4
- Produces:
  - `class Session(root, data_dir)`: `index`, `previews`, `start_check()` (ignored while one runs), `status() -> dict`, `close()` (stops the check and waits)
  - `class Server(app)`: `url` (with key), `start()`, `stop()`, `seen: threading.Event` set by every accepted request. `app` offers `session`, `pick_folder()` and `open_folder(path)`.

| Request | Result |
|---|---|
| `GET /?key=K` | sets cookie `photomap_<port>` (HttpOnly, SameSite=Strict), redirects to `/` |
| `GET /`, `/web/<file>` | page files; only names that exist in `web/` |
| `GET /api/status` | `state` (`checking`/`idle`/`offline`), `done`, `total`, the `counts()` fields, `version`, `folder`, `view` |
| `GET /api/photos` | `{"version": n, "photos": [[id, lat, lon, approximate 0/1], ...]}` |
| `POST /api/details` `{"ids": [...]}` | `[{id, folder, name, taken, approximate, v}]`, newest folder first (by its latest capture time), then capture time |
| `GET /preview/<id>?v=`, `/photo/<id>?v=` | image; 404 if unknown or unreadable |
| `POST /api/check`, `/api/pick-folder`, `/api/open` `{"folder"}`, `/api/view` `{"lat","lon","zoom"}` | 204 |

- [ ] **Step 1: Failing tests** against a real server on a free port
  - no or wrong key: 403 on every route, photos included; right key: 200
  - `Host: evil.example` gives 403; POST with a foreign `Origin` gives 403
  - `/web/../server.py` and its `%2e%2e` form give 404; `/photo/999` gives 404
  - photo in `Žusterna #1 & 100%/<b>.jpg`-style names (without characters Windows forbids) is served and named exactly in details
  - the listening address is `127.0.0.1`
  - the view is stored and returned after reopening the session
  - offline main folder: state `offline`, photos still listed
- [ ] **Step 2: Run, FAIL**
- [ ] **Step 3: Implement** with `ThreadingHTTPServer`, key from `secrets.token_urlsafe(32)` compared with `secrets.compare_digest`. Headers: `Referrer-Policy: strict-origin-when-cross-origin` (OSM requires a referrer), `X-Content-Type-Options: nosniff`, and a CSP allowing only `'self'`, `data:` images and the tile host. The view is kept in the index, because the port, and so browser storage, changes at every start.
- [ ] **Step 4: PASS. Step 5: Commit** `feat: local web server`

### Task 6: Map page

**Files:** Create `browser/web/index.html`, `map.js`, `map.css`, `vendor/` (Leaflet 1.9.4 and markercluster 1.5.3 with licence files), `tests/make_demo.py`

**Interfaces - Consumes:** the Task 5 table. **Produces:** `make_demo.py <folder>`: 300 photos in 6 folders and 4 countries, with borrowed ones, a HEIC, one damaged file, one single-photo place and one folder with special characters.

- [ ] **Step 1: Page and map.** Tile address is one constant at the top of `map.js`; OSM credit shown. Cluster options: `zoomToBoundsOnClick: false`, `spiderfyOnMaxZoom: false`, `showCoverageOnHover: false`, `chunkedLoading: true`. An icon is hollow only when every photo in it is approximate. A single photo is a small circle without a number.
- [ ] **Step 2: Panel.** Any circle opens it through `/api/details`. Grouped by folder with counts; previews use `loading="lazy"`; "approximate" label; a failed preview shows the file name on grey. Names are inserted with `textContent` only.
- [ ] **Step 3: Large view.** Previous/next buttons, arrow keys, Esc; folder, name, capture time.
- [ ] **Step 4: Status line.** Poll status every 2 s while checking, otherwise every 15 s. Reload points when `version` changes, at most every 10 s, keeping position and panel. When requests fail or give 403: "PhotoMap is not running. Start it again." Buttons **Check now** and **Folder...**. Save the view 1 s after the last move; without a saved view, fit all photos.
- [ ] **Step 5: Check in headless Edge** on the demo album, looking at screenshots of: start view; panel open; special-character folder; large view of the HEIC; server stopped. No errors in the browser console.
- [ ] **Step 6: Commit** `feat: map page`

### Task 7: Program start and exit

**Files:** Create `browser/app.py`, `photomap_browser.py`, `photomap-browser.cmd`, `tests/test_app.py`; modify `README.md`

**Interfaces:**
- Consumes: Task 5 `Session`, `Server`
- Produces: `app.main(argv) -> int`; `app.IdleTimer(ticks: int)` with `tick(seen: bool, checking: bool) -> bool`, true meaning exit

- [ ] **Step 1: Failing tests**
  - `IdleTimer`: exits after 30 quiet ticks; a request restarts the count; never exits while checking. Ticks are counted, not clock time, so sleep does not trigger an exit.
  - the last folder is remembered in `settings.json`; a folder argument with a stray trailing quote works
  - `running.json` of a live server: a second start opens that address (and passes on its folder argument) and returns 0; a stale file is ignored
  - switching folder closes the old session and keeps its database
- [ ] **Step 2: Run, FAIL**
- [ ] **Step 3: Implement.** The main thread ticks every 10 s and runs the tkinter folder dialog when the server asks for it. The dialog also appears when no folder is known or the last one was never indexed and is missing. Log to `%LOCALAPPDATA%\PhotoMap\photomap.log`; a start failure shows a message box with the error. `photomap-browser.cmd` prepares `.venv` the same way as `photomap.cmd`.
- [ ] **Step 4: PASS. Step 5: README section** for the browser version. **Step 6: Commit** `feat: PhotoMap browser program`

### Task 8: Package for colleagues

**Files:** Create `build.cmd`, `requirements-build.txt` (`pyinstaller>=6.22,<7`), `licences/`; modify `.gitignore` (`build/`, `dist/`), `README.md`

- [ ] **Step 1: `build.cmd`** makes `dist\PhotoMap\PhotoMap.exe` (folder build, no console window, `browser/web` included) and `dist\PhotoMap.zip` with a short `README.txt`: how to start, the Windows warning, where data is stored, how to remove it.
- [ ] **Step 2: Licences.** pillow-heif's own code is BSD, but its Windows build includes x265, so its authors state GPLv2 for the binary. The zip therefore carries all licence texts (copied from the installed packages and `vendor/`) and links to the sources of PhotoMap and the bundled libraries. PhotoMap itself is MIT (`LICENSE`, already in the repository).
- [ ] **Step 3: Test the build** with `PATH` reduced to the Windows folders and an empty `LOCALAPPDATA`, on the demo album: map, HEIC large view, second start, exit after closing the page.
- [ ] **Step 4: User checks the zip on a computer without Python.** This cannot be verified here.
- [ ] **Step 5: Commit** `build: Windows package`

### Task 9: Real album

- [ ] **Step 1:** Run on the real album (about 50 minutes, background). Confirm that the map fills in while scanning, and that stopping and restarting continues.
- [ ] **Step 2:** Measure and report: circles visible within 3 s of starting with an existing database; an unchanged check reads 0 photos and takes about as long as the listing (14 s measured); number of photos placed by borrowing.
- [ ] **Step 3:** Compare the list of file sizes and dates before and after: no photo changed.
- [ ] **Step 4:** Fix what this shows, with a test for each defect. Commit.
