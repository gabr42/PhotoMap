"""The database of photos in one folder tree."""
import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from browser.borrow import borrow

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,  -- never reused, previews are named after it
  folder TEXT NOT NULL,
  name TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  taken TEXT,
  state TEXT NOT NULL,
  lat REAL,
  lon REAL,
  borrowed_from INTEGER,
  UNIQUE (folder, name)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
COLUMNS = "id, folder, name, size, mtime_ns, taken, state, lat, lon, borrowed_from"


class FileInfo(NamedTuple):
    folder: str     # relative to the main folder, "" for the main folder itself
    name: str
    size: int
    mtime_ns: int


class Photo(NamedTuple):
    id: int
    folder: str
    name: str
    size: int
    mtime_ns: int
    taken: datetime | None
    state: str      # gps, none, damaged, retry (could not be opened, read it again)
    location: tuple[float, float] | None
    borrowed_from: int | None


def database_path(data_dir, root):
    key = os.path.normcase(os.path.abspath(root))
    return Path(data_dir) / f"{hashlib.sha1(key.encode()).hexdigest()}.sqlite"


def _photo(row):
    id, folder, name, size, mtime_ns, taken, state, lat, lon, borrowed_from = row
    return Photo(id, folder, name, size, mtime_ns,
                 datetime.fromisoformat(taken) if taken else None, state,
                 None if lat is None else (lat, lon), borrowed_from)


class Index:
    """Can be used from several threads."""

    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._changed = False
        # starts with the clock, so that another folder never has the same version
        self.version = time.time_ns() // 1_000_000

    def close(self):
        with self._lock:
            self._db.close()

    def _query(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _change(self, sql, rows):
        with self._lock:
            self._db.executemany(sql, rows)
            self._changed = True

    def all(self):
        return [_photo(r) for r in self._query(f"SELECT {COLUMNS} FROM photos")]

    def get(self, id):
        return next(iter(self.get_many([id])), None)

    def get_many(self, ids):
        return [_photo(r) for r in self._query(
            f"SELECT {COLUMNS} FROM photos WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(list(ids)),))]

    def store(self, file, state, taken, location):
        lat, lon = location or (None, None)
        self._change(
            "INSERT INTO photos (folder, name, size, mtime_ns, taken, state, lat, lon)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (folder, name) DO UPDATE SET size=excluded.size,"
            " mtime_ns=excluded.mtime_ns, taken=excluded.taken, state=excluded.state,"
            " lat=excluded.lat, lon=excluded.lon",
            [(*file, taken.isoformat() if taken else None, state, lat, lon)])

    def move(self, id, file):
        self._change("UPDATE photos SET folder=?, name=?, size=?, mtime_ns=? WHERE id=?",
                     [(*file, id)])

    def remove(self, ids):
        self._change("DELETE FROM photos WHERE id=?", [(id,) for id in ids])

    def update_borrowed(self, folders):
        with self._lock:
            for folder in folders:
                rows = [_photo(r) for r in self._query(
                    f"SELECT {COLUMNS} FROM photos WHERE folder=?", (folder,))]
                loans = borrow([(p.id, p.taken, p.location) for p in rows])
                changes = [(loans.get(p.id), p.id) for p in rows
                           if p.borrowed_from != loans.get(p.id)]
                if changes:
                    self._change("UPDATE photos SET borrowed_from=? WHERE id=?", changes)

    @contextmanager
    def batch(self):
        """Saves all changes made inside, or none; other threads wait meanwhile."""
        with self._lock:
            try:
                yield
            except BaseException:
                self._db.rollback()
                self._changed = False
                raise
            self.commit()

    def commit(self):
        with self._lock:
            self._db.commit()
            if self._changed:
                self._changed = False
                self.version += 1

    def points(self):
        """[(id, lat, lon, approximate)] of all photos that have a place on the map."""
        return [(id, lat, lon, bool(approximate)) for id, lat, lon, approximate in self._query(
            "SELECT id, lat, lon, 0 FROM photos WHERE lat IS NOT NULL"
            " UNION ALL SELECT p.id, l.lat, l.lon, 1 FROM photos p"
            " JOIN photos l ON l.id = p.borrowed_from WHERE p.lat IS NULL")]

    def counts(self):
        row, = self._query(
            "SELECT count(lat), count(CASE WHEN lat IS NULL THEN borrowed_from END),"
            " count(CASE WHEN state IN ('damaged', 'retry') AND lat IS NULL"
            " AND borrowed_from IS NULL THEN 1 END),"
            " count(*) FROM photos")
        located, borrowed, damaged, total = row
        return {"located": located, "borrowed": borrowed,
                "unlocated": total - located - borrowed - damaged, "damaged": damaged}

    def get_setting(self, key):
        rows = self._query("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0][0] if rows else None

    def set_setting(self, key, value):
        with self._lock:
            self._db.execute("INSERT INTO settings VALUES (?, ?)"
                             " ON CONFLICT (key) DO UPDATE SET value=excluded.value", (key, value))
            self._db.commit()
