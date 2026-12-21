import errno
import unittest
from datetime import datetime
from unittest import mock

from PIL import Image

from helpers import TempDirCase, make_photo, pm

TAKEN = datetime(2025, 8, 1, 10, 20, 30)


class ReadPhotoTests(TempDirCase):
    def test_time_and_location(self):
        for name, fmt in (("a.jpg", "JPEG"), ("b.heic", "HEIF")):
            with self.subTest(fmt):
                info = pm.read_photo(make_photo(self.dir / name, 45.5, -13.25, TAKEN, fmt))
                self.assertEqual(info.taken, TAKEN)
                self.assertAlmostEqual(info.location[0], 45.5, 4)
                self.assertAlmostEqual(info.location[1], -13.25, 4)

    def test_time_without_location(self):
        info = pm.read_photo(make_photo(self.dir / "a.jpg", taken=TAKEN))
        self.assertEqual(info, (TAKEN, None))

    def test_bad_time_is_none(self):
        for taken in ("0000:00:00 00:00:00", "    :  :     :  :  ", None):
            with self.subTest(taken):
                info = pm.read_photo(make_photo(self.dir / "a.jpg", 45.5, 13.5, taken))
                self.assertIsNone(info.taken)
                self.assertIsNotNone(info.location)

    def test_time_with_trailing_zero_byte(self):
        info = pm.read_photo(make_photo(self.dir / "a.jpg", taken="2025:08:01 10:20:30\0"))
        self.assertEqual(info.taken, TAKEN)

    def test_missing_file_is_cannot_open(self):
        with self.assertRaises(pm.CannotOpen):
            pm.read_photo(self.dir / "missing.jpg")

    def test_network_error_while_reading_is_cannot_open(self):
        path = make_photo(self.dir / "a.jpg")
        with mock.patch.object(Image, "open", side_effect=OSError(errno.EIO, "x")):
            with self.assertRaises(pm.CannotOpen):
                pm.read_photo(path)

    def test_garbage_is_damaged(self):
        path = self.dir / "x.jpg"
        path.write_bytes(b"this is not a photo" * 50)
        with self.assertRaises(Exception) as caught:
            pm.read_photo(path)
        self.assertNotIsInstance(caught.exception, (pm.CannotOpen, AttributeError))

    def test_huge_panorama_limit(self):
        import browser  # noqa: F401 - the import raises the limit
        self.assertEqual(Image.MAX_IMAGE_PIXELS, 1_000_000_000)


if __name__ == "__main__":
    unittest.main()
