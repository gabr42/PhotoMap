import unittest
from datetime import datetime, timedelta
from pathlib import Path

from helpers import TempDirCase
from browser.index import FileInfo, Index, database_path

T0 = datetime(2025, 8, 1, 10, 0, 0)
HERE = (45.5, 13.5)


class IndexTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.index = self.open()

    def open(self):
        index = Index(self.dir / "test.sqlite")
        self.addCleanup(index.close)
        return index

    def add(self, name, state="none", taken=None, location=None, folder="trip", mtime=1):
        self.index.store(FileInfo(folder, name, 100, mtime), state, taken, location)
        return next(p.id for p in self.index.all() if (p.folder, p.name) == (folder, name))

    def test_data_survives_reopening(self):
        self.add("Žusterna.jpg", "gps", T0, HERE)
        self.index.commit()
        self.index.close()
        photo, = self.open().all()
        self.assertEqual(photo[1:], ("trip", "Žusterna.jpg", 100, 1, T0, "gps", HERE, None))

    def test_store_again_keeps_id(self):
        first = self.add("a.jpg", "none")
        self.assertEqual(self.add("a.jpg", "gps", T0, HERE, mtime=2), first)
        self.assertEqual(self.index.get(first).mtime_ns, 2)

    def test_ids_are_not_reused(self):
        old = self.add("a.jpg")
        self.index.remove([old])
        self.assertIsNone(self.index.get(old))
        self.assertGreater(self.add("b.jpg"), old)

    def test_move_keeps_id_and_data(self):
        photo = self.add("a.jpg", "gps", T0, HERE)
        self.index.move(photo, FileInfo("other", "b.jpg", 100, 1))
        moved = self.index.get(photo)
        self.assertEqual((moved.folder, moved.name, moved.location), ("other", "b.jpg", HERE))

    def test_borrowing_stays_inside_the_folder(self):
        lender = self.add("a.jpg", "gps", T0, HERE)
        same = self.add("b.jpg", taken=T0 + timedelta(minutes=5))
        other = self.add("c.jpg", taken=T0, folder="other")
        self.index.update_borrowed({"trip", "other"})
        self.assertEqual(self.index.get(same).borrowed_from, lender)
        self.assertIsNone(self.index.get(other).borrowed_from)
        self.assertEqual(sorted(self.index.points()),
                         [(lender, *HERE, False), (same, *HERE, True)])

    def test_loan_ends_when_lender_is_removed(self):
        lender = self.add("a.jpg", "gps", T0, HERE)
        borrower = self.add("b.jpg", taken=T0)
        self.index.update_borrowed({"trip"})
        self.index.remove([lender])
        self.index.update_borrowed({"trip"})
        self.assertIsNone(self.index.get(borrower).borrowed_from)
        self.assertEqual(self.index.points(), [])

    def test_get_many_with_very_many_ids(self):
        a, b = self.add("a.jpg"), self.add("b.jpg")
        self.assertEqual({p.id for p in self.index.get_many(range(1, 20001))}, {a, b})

    def test_counts(self):
        self.add("a.jpg", "gps", T0, HERE)
        self.add("b.jpg", taken=T0)
        self.add("c.jpg")
        self.add("d.jpg", "damaged")
        self.index.update_borrowed({"trip"})
        self.assertEqual(self.index.counts(),
                         {"located": 1, "borrowed": 1, "unlocated": 1, "damaged": 1})

    def test_unopened_photo_with_a_loan_is_counted_once(self):
        self.add("a.jpg", "gps", T0, HERE)
        self.add("b.jpg", "retry", T0)
        self.index.update_borrowed({"trip"})
        self.assertEqual(self.index.counts(),
                         {"located": 1, "borrowed": 1, "unlocated": 0, "damaged": 0})

    def test_version_grows_only_with_changes(self):
        self.add("a.jpg")
        before = self.index.version
        self.index.commit()
        changed = self.index.version
        self.assertGreater(changed, before)
        self.index.set_setting("view", "x")
        self.index.commit()
        self.assertEqual(self.index.version, changed)

    def test_settings_survive_reopening(self):
        self.assertIsNone(self.index.get_setting("view"))
        self.index.set_setting("view", "1")
        self.index.set_setting("view", "2")
        self.index.close()
        self.assertEqual(self.open().get_setting("view"), "2")

    def test_database_path_ignores_case_and_trailing_slash(self):
        a = database_path(Path("d"), "C:\\Photos\\Album")
        self.assertEqual(a, database_path(Path("d"), "c:\\photos\\ALBUM\\"))
        self.assertNotEqual(a, database_path(Path("d"), "C:\\Photos"))


if __name__ == "__main__":
    unittest.main()
