import io
import unittest

import pillow_heif
from PIL import Image

from helpers import TempDirCase, make_photo
from browser.index import Photo
from browser.previews import Previews


def record(id=1, mtime=1, name="a.jpg"):
    return Photo(id, "", name, 1, mtime, None, "gps", None, None)


def opened(data):
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


class PreviewTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.cache = self.dir / "cache"
        self.previews = Previews(self.cache)

    def test_size(self):
        path = make_photo(self.dir / "a.jpg", size=(4000, 3000))
        image = opened(self.previews.preview(record(), path))
        self.assertEqual((image.format, image.size), ("JPEG", (320, 240)))

    def test_small_photo_is_not_enlarged(self):
        path = make_photo(self.dir / "a.jpg", size=(100, 50))
        self.assertEqual(opened(self.previews.preview(record(), path)).size, (100, 50))

    def test_rotation(self):
        path = make_photo(self.dir / "a.jpg", size=(4000, 3000), orientation=6)
        self.assertEqual(opened(self.previews.preview(record(), path)).size, (240, 320))

    def test_second_time_comes_from_cache(self):
        path = make_photo(self.dir / "a.jpg")
        first = self.previews.preview(record(), path)
        path.unlink()
        self.assertEqual(self.previews.preview(record(), path), first)

    def test_changed_photo_gets_a_new_preview(self):
        self.previews.preview(record(), make_photo(self.dir / "a.jpg", size=(100, 50)))
        path = make_photo(self.dir / "a.jpg", size=(50, 100))
        self.assertEqual(opened(self.previews.preview(record(mtime=2), path)).size, (50, 100))

    def test_drop(self):
        self.previews.preview(record(), make_photo(self.dir / "a.jpg"))
        self.previews.drop([record(), record(id=2)])
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_unusual_colours(self):
        Image.new("CMYK", (400, 400)).save(self.dir / "cmyk.jpg")
        Image.new("L", (400, 400)).save(self.dir / "grey.jpg")
        pillow_heif.from_bytes("RGB;16", (400, 400), bytes(400 * 400 * 6)).save(self.dir / "deep.heic")
        for id, name in enumerate(("cmyk.jpg", "grey.jpg", "deep.heic")):
            with self.subTest(name):
                image = opened(self.previews.preview(record(id, name=name), self.dir / name))
                self.assertEqual((image.mode, image.size), ("RGB", (320, 320)))

    def test_damaged_photo_leaves_nothing_behind(self):
        path = self.dir / "a.jpg"
        path.write_bytes(b"garbage")
        with self.assertRaises(OSError):
            self.previews.preview(record(), path)
        self.assertEqual([p for p in self.cache.glob("*")], [])

    def test_full_jpg_is_the_original(self):
        path = make_photo(self.dir / "a.jpg")
        self.assertEqual(self.previews.full(record(), path), (path.read_bytes(), "image/jpeg"))

    def test_full_heic_is_converted(self):
        path = make_photo(self.dir / "a.heic", fmt="HEIF", size=(400, 300))
        data, content_type = self.previews.full(record(name="a.heic"), path)
        image = opened(data)
        self.assertEqual((content_type, image.format, image.size), ("image/jpeg", "JPEG", (400, 300)))


if __name__ == "__main__":
    unittest.main()
