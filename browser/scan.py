"""Brings the index up to date, reading only new and changed photos."""
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import photomap
from browser.index import FileInfo

THREADS = 8
BATCH = 200     # photos between two saves


class RootUnavailable(Exception):
    """The main folder cannot be listed; nothing may be concluded about its photos."""


class Listing(NamedTuple):
    files: list
    failed_folders: set


class Result(NamedTuple):
    added: int
    changed: int
    moved: int
    removed: int
    read: int


def _list_folder(root, folder):
    """Returns (files, subfolders, error)."""
    files, folders = [], []
    try:
        with os.scandir(os.path.join(root, folder)) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if not entry.is_junction():
                        folders.append(os.path.join(folder, entry.name))
                elif os.path.splitext(entry.name)[1].lower() in photomap.EXTENSIONS:
                    stat = entry.stat()
                    files.append(FileInfo(folder, entry.name, stat.st_size, stat.st_mtime_ns))
    except OSError as error:
        return files, folders, error
    return files, folders, None


def list_files(root):
    listing = Listing([], set())
    level = [""]
    with ThreadPoolExecutor(THREADS) as pool:
        while level:
            results = pool.map(lambda folder: (folder, *_list_folder(root, folder)), level)
            level = []
            for folder, files, folders, error in results:
                if error and not folder:
                    raise RootUnavailable(f"Cannot list {root}: {error}") from error
                if error:
                    listing.failed_folders.add(folder)
                listing.files.extend(files)
                level.extend(folders)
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
    listing = list_files(root)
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

    index.remove([p.id for p in removed])
    for photo, file in moves:
        index.move(photo.id, file)
        if photo.state == "retry":
            old[file] = photo
            retry.append(file)
    index.update_borrowed({p.folder for p in removed} | {p.folder for p, _ in moves}
                          | {f.folder for f in moved_files})
    if removed or moves:
        index.commit()
    on_dropped(removed)

    todo = added + list(changed) + retry
    done = 0
    progress(0, len(todo))

    def read(file):
        return None if stop.is_set() else _read(os.path.join(root, file.folder, file.name))

    with ThreadPoolExecutor(THREADS) as pool:
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            folders, dropped = set(), []
            for file, result in zip(batch, pool.map(read, batch)):
                if result is None:  # stopped, stays for the next time
                    continue
                state, taken, location = result
                if state == "retry" and file in old:
                    taken, location = old[file].taken, old[file].location
                index.store(file, state, taken, location)
                folders.add(file.folder)
                if file in changed:
                    dropped.append(old[file])
                done += 1
                progress(done, len(todo))
            index.update_borrowed(folders)
            index.commit()
            on_dropped(dropped)
            if stop.is_set():
                break
    return Result(len(added), len(changed), len(moves), len(removed), done)
