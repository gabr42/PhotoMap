import ctypes
import os
import shutil
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from helpers import TempDirCase, make_photo, pm
from browser import scan
from browser.index import Index

T0 = datetime(2025, 8, 1, 10, 0, 0)


class ScanTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.root = self.dir / "album"
        self.root.mkdir()
        self.index = Index(self.dir / "test.sqlite")
        self.addCleanup(self.index.close)
        self.stop = threading.Event()
        self.dropped = []
        self.reads = []

    def photo(self, name, *args, **kwargs):
        return make_photo(self.root / name, *args, **kwargs)

    def update(self, read=None):
        self.reads.clear()
        self.dropped.clear()
        real = pm.read_photo

        def counted(path):
            self.reads.append(Path(path).name)
            return (read or real)(path)

        with mock.patch.object(pm, "read_photo", counted):
            return scan.update(self.root, self.index, lambda done, total: None,
                               self.stop, self.dropped.extend)

    def by_name(self):
        return {p.name: p for p in self.index.all()}

    def test_first_run_reads_all_and_second_none(self):
        self.photo("a.jpg", 45.5, 13.5, T0)
        self.photo("sub/deep/b.JPG", taken=T0)
        self.photo("sub/c.heic", 45.5, 13.5, T0, "HEIF")
        (self.root / "notes.txt").write_text("x")
        self.assertEqual(self.update().read, 3)
        photos = self.by_name()
        self.assertEqual({n: (p.folder, p.state) for n, p in photos.items()},
                         {"a.jpg": ("", "gps"), "b.JPG": (os.path.join("sub", "deep"), "none"),
                          "c.heic": ("sub", "gps")})
        self.assertEqual(self.update(), (0, 0, 0, 0, 0, 0, 0))
        self.assertEqual(self.reads, [])

    def test_added_and_changed(self):
        self.photo("a.jpg")
        self.update()
        old = self.by_name()["a.jpg"]
        self.photo("a.jpg", 45.5, 13.5, T0)
        self.photo("b.jpg")
        result = self.update()
        self.assertEqual((result.added, result.changed), (1, 1))
        self.assertEqual(sorted(self.reads), ["a.jpg", "b.jpg"])
        new = self.by_name()["a.jpg"]
        self.assertEqual((new.id, new.state), (old.id, "gps"))
        self.assertEqual(self.dropped, [old])

    def test_changed_date_alone_is_noticed(self):
        path = self.photo("a.jpg")
        self.update()
        os.utime(path, ns=(1, path.stat().st_mtime_ns + 2_000_000_000))
        self.assertEqual(self.update().changed, 1)

    def test_removed(self):
        self.photo("a.jpg")
        self.photo("b.jpg")
        self.update()
        old = self.by_name()["a.jpg"]
        (self.root / "a.jpg").unlink()
        self.assertEqual(self.update().removed, 1)
        self.assertEqual(list(self.by_name()), ["b.jpg"])
        self.assertEqual(self.dropped, [old])

    def test_moved_photo_is_not_read_and_loans_follow(self):
        self.photo("one/gps.jpg", 45.5, 13.5, T0)
        self.photo("one/near.jpg", taken=T0 + timedelta(minutes=1))
        self.photo("two/near.jpg", taken=T0 + timedelta(minutes=2), size=(65, 65))
        self.update()
        before = self.index.all()
        self.assertEqual(self.index.counts()["borrowed"], 1)
        shutil.move(self.root / "one/gps.jpg", self.root / "two/renamed.jpg")
        self.assertEqual(self.update(), (0, 0, 1, 0, 0, 0, 0))
        self.assertEqual(self.reads, [])
        gps = self.by_name()["renamed.jpg"]
        self.assertEqual(gps.id, next(p.id for p in before if p.name == "gps.jpg"))
        self.assertEqual([p.folder for p in self.index.all() if p.borrowed_from == gps.id], ["two"])

    def test_ambiguous_move_is_read(self):
        for name in ("a.jpg", "b.jpg", "keep.jpg"):
            os.utime(self.photo(name), ns=(10**18, 10**18))
        self.update()
        shutil.move(self.root / "a.jpg", self.root / "new.jpg")
        (self.root / "b.jpg").unlink()
        result = self.update()
        self.assertEqual((result.added, result.moved, result.removed), (1, 0, 2))
        self.assertEqual(self.reads, ["new.jpg"])

    def test_missing_main_folder_keeps_everything(self):
        self.photo("a.jpg")
        self.update()
        self.root.rename(self.dir / "elsewhere")
        with self.assertRaises(scan.RootUnavailable):
            self.update()
        self.assertEqual(list(self.by_name()), ["a.jpg"])

    def test_suddenly_empty_main_folder_keeps_everything(self):
        self.photo("a.jpg")
        self.update()
        (self.root / "a.jpg").unlink()
        with self.assertRaises(scan.RootUnavailable):
            self.update()
        self.assertEqual(list(self.by_name()), ["a.jpg"])

    def test_empty_folder_the_first_time_is_fine(self):
        self.assertEqual(self.update(), (0, 0, 0, 0, 0, 0, 0))

    def test_unlistable_subfolder_keeps_its_photos(self):
        for name in ("a.jpg", "sub/b.jpg", "sub/deep/c.jpg", "subway/d.jpg"):
            self.photo(name)
        self.update()
        (self.root / "subway/d.jpg").unlink()
        real = os.scandir

        def scandir(path):
            if Path(path).name == "sub":
                raise PermissionError(13, "denied")
            return real(path)

        with mock.patch.object(os, "scandir", scandir), self.assertLogs(level="WARNING"):
            result = self.update()
        self.assertEqual((result.removed, result.failed_folders), (1, 1))
        self.assertEqual(set(self.by_name()), {"a.jpg", "b.jpg", "c.jpg"})

    def test_unopened_is_retried_and_damaged_is_not(self):
        self.photo("locked.jpg", 45.5, 13.5, T0)
        (self.root / "bad.jpg").write_bytes(b"garbage")

        def locked(path):
            if Path(path).name == "locked.jpg":
                raise pm.CannotOpen("locked")
            raise ValueError("damaged")

        self.update(locked)
        self.assertEqual({n: p.state for n, p in self.by_name().items()},
                         {"locked.jpg": "retry", "bad.jpg": "damaged"})
        self.update()
        self.assertEqual(self.reads, ["locked.jpg"])
        self.assertEqual(self.by_name()["locked.jpg"].state, "gps")

    def test_changed_but_unopened_keeps_old_data(self):
        path = self.photo("a.jpg", 45.5, 13.5, T0)
        self.update()
        os.utime(path, ns=(1, path.stat().st_mtime_ns + 2_000_000_000))

        def locked(path):
            raise pm.CannotOpen("locked")

        self.update(locked)
        photo = self.by_name()["a.jpg"]
        self.assertEqual((photo.state, photo.taken), ("retry", T0))
        self.assertAlmostEqual(photo.location[0], 45.5, 4)
        self.update()
        self.assertEqual(self.reads, ["a.jpg"])

    def test_interrupted_scan_continues(self):
        source = self.photo("000.jpg")
        for i in range(1, 600):
            shutil.copy(source, self.root / f"{i:03}.jpg")
        real, lock = pm.read_photo, threading.Lock()
        calls = []

        def stopping(path):
            with lock:
                calls.append(path)
                if len(calls) == 250:
                    self.stop.set()
            return real(path)

        self.update(stopping)
        stored = len(self.index.all())
        self.assertTrue(200 <= stored < 600, stored)
        self.stop.clear()
        self.assertEqual(self.update().read, 600 - stored)
        self.assertEqual(len(self.index.all()), 600)

    def test_stop_ends_the_listing(self):
        self.photo("a/1.jpg")
        self.photo("b/2.jpg")
        self.update()
        real, listed = os.scandir, []

        def scandir(path):
            listed.append(path)
            self.stop.set()
            return real(path)

        with mock.patch.object(os, "scandir", scandir):
            self.update()
        self.assertEqual(len(listed), 1)
        self.assertEqual(set(self.by_name()), {"1.jpg", "2.jpg"})

    def test_progress(self):
        self.photo("a.jpg")
        self.photo("b.jpg")
        seen = []
        scan.update(self.root, self.index, lambda *a: seen.append(a), self.stop, lambda p: None)
        self.assertEqual((seen[0], seen[-1]), ((0, 2), (2, 2)))

    def test_share_lost_while_reading(self):
        for i in range(40):
            self.photo(f"{i:02}.jpg", 45.5, 13.5, T0)
        real, lock, calls = pm.read_photo, threading.Lock(), []

        def losing(path):
            with lock:
                calls.append(path)
                if len(calls) == 20:
                    self.root.rename(self.dir / "gone")
            try:
                return real(path)
            except PermissionError as error:
                raise pm.CannotOpen("lost") from error

        real_rename = Path.rename

        def patient_rename(source, target):     # Windows refuses while a photo is open
            for _ in range(200):
                try:
                    return real_rename(source, target)
                except PermissionError:
                    threading.Event().wait(0.01)
            raise AssertionError("cannot rename")

        with mock.patch.object(Path, "rename", patient_rename), self.assertRaises(scan.RootUnavailable):
            self.update(losing)
        photos = self.index.all()
        self.assertTrue(0 < len(photos) < 40, len(photos))
        self.assertEqual({p.state for p in photos}, {"gps"})

    def test_share_lost_while_listing(self):
        self.photo("a.jpg")
        self.photo("sub/b.jpg")
        self.update()
        real, calls = os.scandir, []

        def scandir(path):
            calls.append(path)
            if len(calls) > 1:
                raise OSError(53, "network path not found")
            return real(path)

        with mock.patch.object(os, "scandir", scandir), self.assertLogs(level="WARNING"), \
                self.assertRaises(scan.RootUnavailable):
            self.update()
        self.assertEqual(set(self.by_name()), {"a.jpg", "b.jpg"})

    def test_kill_in_a_batch_leaves_no_half_finished_photos(self):
        self.photo("a.jpg", 45.5, 13.5, T0)
        self.photo("b.jpg", taken=T0)

        def progress(done, total):
            self.index.set_setting("view", "x")     # the page saves the map position meanwhile

        with mock.patch.object(self.index, "update_borrowed", side_effect=[None, SystemExit]), \
                self.assertRaises(SystemExit):
            scan.update(self.root, self.index, progress, self.stop, lambda p: None)
        again = Index(self.dir / "test.sqlite")
        self.addCleanup(again.close)
        self.assertEqual(again.all(), [])

    def test_online_only_photos_are_not_downloaded(self):
        offline = 0x1000    # an attribute that a test may set, unlike those of OneDrive
        path = self.photo("a.jpg")
        self.photo("b.jpg")
        ctypes.windll.kernel32.SetFileAttributesW(str(path), offline)
        with mock.patch.object(scan, "ONLINE_ONLY", offline):
            self.assertEqual(self.update().online, 1)
            self.assertEqual(self.reads, ["b.jpg"])
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x80)
            self.assertEqual(self.update().online, 0)
            self.assertEqual(self.reads, ["a.jpg"])
            ctypes.windll.kernel32.SetFileAttributesW(str(path), offline)
            self.update()
        self.assertEqual(set(self.by_name()), {"a.jpg", "b.jpg"})

    def test_impossible_name_does_not_stop_the_check(self):
        self.photo("a.jpg")
        self.photo("\ud800.jpg")
        with self.assertLogs(level="WARNING"):
            self.update()
        self.assertEqual(list(self.by_name()), ["a.jpg"])


if __name__ == "__main__":
    unittest.main()
