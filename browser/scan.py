"""Brings the index up to date, reading only new and changed photos."""
import logging
import os
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import photomap
from browser.index import FileInfo

THREADS = 8
BATCH = 200     # photos between two saves
# Windows would download these when read (RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS)
ONLINE_ONLY = 0x40000 | 0x400000
log = logging.getLogger(__name__)


class RootUnavailable(Exception):
    """The main folder cannot be listed; nothing may be concluded about its photos."""


class Stopped(Exception):
    """The listing is not complete; nothing may be concluded from it."""


class Listing(NamedTuple):
    files: list
    failed_folders: set
    online: set     # those of files that are only in the cloud


class Result(NamedTuple):
    added: int
    changed: int
    moved: int
    removed: int
    read: int
    failed_folders: int
    online: int     # new or changed, but only in the cloud and so not read


def _is_storable(name):
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def _check_root(root):
    """Raises RootUnavailable if the main folder cannot be listed now."""
    try:
        with os.scandir(root) as entries:
            next(entries, None)
    except OSError as error:
        raise RootUnavailable(f"Lost the connection to {root}: {error}") from error


def _list_folder(root, folder):
    """Returns (files, online files, subfolders, error)."""
    files, online, folders = [], [], []
    try:
        with os.scandir(os.path.join(root, folder)) as entries:
            for entry in entries:
                if not _is_storable(entry.name):
                    log.warning("Skipped, the name is not valid text: %a in %s", entry.name, folder)
                elif entry.is_dir(follow_symlinks=False):
                    if not entry.is_junction():
                        folders.append(os.path.join(folder, entry.name))
                elif os.path.splitext(entry.name)[1].lower() in photomap.EXTENSIONS:
                    stat = entry.stat()
                    files.append(FileInfo(folder, entry.name, stat.st_size, stat.st_mtime_ns))
                    if stat.st_file_attributes & ONLINE_ONLY:
                        online.append(files[-1])
    except OSError as error:
        return files, online, folders, error
    return files, online, folders, None


def list_files(root, stop):
    def list_next(folder):
        if stop.is_set():
            raise Stopped
        return folder, *_list_folder(root, folder)

    listing = Listing([], set(), set())
    level = [""]
    with ThreadPoolExecutor(THREADS) as pool:
        while level:
            results = pool.map(list_next, level)
            level = []
            for folder, files, online, folders, error in results:
                if error and not folder:
                    raise RootUnavailable(f"Cannot list {root}: {error}") from error
                if error:
                    log.warning("Cannot list %s: %s", os.path.join(root, folder), error)
                    listing.failed_folders.add(folder)
                listing.files.extend(files)
                listing.online.update(online)
                level.extend(folders)
    if listing.failed_folders:
        _check_root(root)
    return listing


def _is_under(folder, parents):
    while folder:
        if folder in parents:
            return True
        folder = os.path.dirname(folder)
    return False


def _find_moves(missing, new):
    """Pairs a missing photo with a new file if size and date match only each other."""
    def group(items):
        groups = defaultdict(list)
        for item in items:
            groups[item.size, item.mtime_ns].append(item)
        return groups

    gone, came = group(missing), group(new)
    return [(gone[key][0], came[key][0]) for key in gone
            if len(gone[key]) == 1 and len(came.get(key, ())) == 1]


def _read(path):
    """Returns (state, taken, location)."""
    try:
        info = photomap.read_photo(path)
    except photomap.CannotOpen:
        return "retry", None, None
    except Exception:  # damaged photos fail in many ways
        return "damaged", None, None
    return "gps" if info.location else "none", *info


def update(root, index, progress, stop, on_dropped):
    try:
        listing = list_files(root, stop)
    except Stopped:
        return Result(0, 0, 0, 0, 0, 0, 0)
    known = {(p.folder, p.name): p for p in index.all()}
    if known and not listing.files and not listing.failed_folders:
        raise RootUnavailable(f"No photos found in {root}, although there were some before")

    present = {(f.folder, f.name) for f in listing.files}
    missing = [p for key, p in known.items()
               if key not in present and not _is_under(p.folder, listing.failed_folders)]
    new = [f for f in listing.files if (f.folder, f.name) not in known]
    moves = _find_moves(missing, new)
    moved_ids = {photo.id for photo, _ in moves}
    moved_files = {file for _, file in moves}
    removed = [p for p in missing if p.id not in moved_ids]
    added = [f for f in new if f not in moved_files]
    old = {f: known[f.folder, f.name] for f in listing.files if (f.folder, f.name) in known}
    changed = {f for f, p in old.items() if (f.size, f.mtime_ns) != (p.size, p.mtime_ns)}
    retry = [f for f, p in old.items() if p.state == "retry" and f not in changed]

    with index.batch():
        index.remove([p.id for p in removed])
        for photo, file in moves:
            index.move(photo.id, file)
            if photo.state == "retry":
                old[file] = photo
                retry.append(file)
        index.update_borrowed({p.folder for p in removed} | {p.folder for p, _ in moves}
                              | {f.folder for f in moved_files})
    on_dropped(removed)

    wanted = added + list(changed) + retry
    todo = [f for f in wanted if f not in listing.online]
    done = 0
    progress(0, len(todo))

    lost = threading.Event()

    def read(file):
        if stop.is_set() or lost.is_set():
            return None
        result = _read(os.path.join(root, file.folder, file.name))
        if result[0] == "retry":    # only this photo, or everything?
            try:
                _check_root(root)
            except RootUnavailable:
                lost.set()
                return None
        return result

    with ThreadPoolExecutor(THREADS) as pool:
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            results = []
            for file, result in zip(batch, pool.map(read, batch)):
                if result is None:  # stopped or lost, stays for the next time
                    continue
                results.append((file, *result))
                done += 1
                progress(done, len(todo))
            with index.batch():
                for file, state, taken, location in results:
                    if state == "retry" and file in old:
                        taken, location = old[file].taken, old[file].location
                    index.store(file, state, taken, location)
                index.update_borrowed({file.folder for file, *_ in results})
            on_dropped([old[file] for file, *_ in results if file in changed])
            if lost.is_set():
                _check_root(root)
                raise RootUnavailable(f"Lost the connection to {root} for a while")
            if stop.is_set():
                break
    return Result(len(added), len(changed), len(moves), len(removed), done,
                  len(listing.failed_folders), len(wanted) - len(todo))
