import contextlib
import io
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import photomap as pm


class FakeTiles:
    def __init__(self):
        self.asked = []

    def get(self, z, x, y):
        assert 0 <= x < 2 ** z and 0 <= y < 2 ** z
        self.asked.append((z, x, y))
        return Image.new("RGB", (256, 256), "#c0d0c0")


class FailingTiles:
    def get(self, z, x, y):
        raise pm.MapError("offline")


def photo(path, lat=None, lon=None, fmt="JPEG"):
    exif = Image.Exif()
    if lat is not None:
        def dms(v):
            v = abs(v)
            return (int(v), int(v * 60 % 60), v * 3600 % 60)
        exif[pm.GPS_IFD] = {1: "S" if lat < 0 else "N", 2: dms(lat),
                            3: "W" if lon < 0 else "E", 4: dms(lon)}
    Image.new("RGB", (64, 64)).save(path, fmt, exif=exif)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_main(self, arg, tiles):
        out = io.StringIO()
        with mock.patch.object(pm, "TileSource", lambda _: tiles), contextlib.redirect_stdout(out):
            code = pm.main([arg])
        return code, out.getvalue()


class ReadingTests(Base):
    def test_hemispheres_jpeg_and_heic(self):
        for name, fmt in (("a.JPG", "JPEG"), ("b.heic", "HEIF")):
            photo(self.dir / name, -33.8568, -151.2153, fmt)
            lat, lon = pm.read_location(self.dir / name)
            self.assertAlmostEqual(lat, -33.8568, 4)
            self.assertAlmostEqual(lon, -151.2153, 4)

    def test_no_location(self):
        photo(self.dir / "none.jpg")
        photo(self.dir / "zero.jpg", 0, 0)
        self.assertIsNone(pm.read_location(self.dir / "none.jpg"))
        self.assertIsNone(pm.read_location(self.dir / "zero.jpg"))

    def test_zero_denominator(self):
        nan = float("nan")
        gps = {1: "N", 2: (nan, nan, nan), 3: "E", 4: (nan, nan, nan)}
        with mock.patch.object(pm.Image, "open") as opened:
            opened.return_value.__enter__.return_value.getexif.return_value.get_ifd.return_value = gps
            self.assertIsNone(pm.read_location("x.jpg"))

    def test_scan(self):
        photo(self.dir / "a.jpg", 44.1, 9.7)
        photo(self.dir / "b.jpg")
        (self.dir / "bad.jpg").write_bytes(b"not a photo")
        (self.dir / "clip.mp4").write_bytes(b"x")
        (self.dir / "sub").mkdir()
        photo(self.dir / "sub" / "c.jpg", 1, 1)
        points, skipped, unreadable = pm.scan_folder(self.dir)
        self.assertEqual((len(points), skipped, len(unreadable)), (1, 1, 1))


class GeometryTests(unittest.TestCase):
    def test_projection(self):
        self.assertEqual(pm.project(0, 0, 0), (128, 128))

    def test_view_contains_all_points_with_margin(self):
        for points in ([(44.05, 8.91), (45.37, 10.16)], [(44, 9), (44.001, 12)],
                       [(-60, -170), (75, 175)], [(46, 14)]):
            view = pm.choose_view(points)
            self.assertEqual(max(view.width, view.height), pm.LONG_SIDE)
            for lat, lon in points:
                x, y = pm.project(lat, lon, view.zoom)
                self.assertTrue(pm.MARGIN - 1 <= x - view.left <= view.width - pm.MARGIN + 1)
                self.assertTrue(pm.MARGIN - 1 <= y - view.top <= view.height - pm.MARGIN + 1)

    def test_single_place_zoom_is_capped(self):
        self.assertEqual(pm.choose_view([(46, 14)]).zoom, pm.MAX_ZOOM)

    def test_date_line(self):
        points = pm.unwrap([(-17, 179.5), (-17, -179.5)])
        self.assertGreater(pm.choose_view(points).zoom, 7)
        self.assertTrue(pm.render(points, FakeTiles()))

    def test_markers_never_overlap_and_keep_all_photos(self):
        import random
        rnd = random.Random(1)
        pixels = [(rnd.gauss(800, 200), rnd.gauss(500, 150)) for _ in range(3000)]
        merged = pm.merge_markers(pixels)
        self.assertEqual(sum(n for *_, n in merged), 3000)
        for i, (x, y, n) in enumerate(merged):
            for ox, oy, on in merged[:i]:
                self.assertGreaterEqual(math.hypot(x - ox, y - oy),
                                        pm.marker_radius(n) + pm.marker_radius(on))

    def test_distant_markers_stay_apart(self):
        self.assertEqual(len(pm.merge_markers([(10, 10), (100, 10)])), 2)


class TileTests(Base):
    def test_cache_and_offline_fallback(self):
        png = io.BytesIO()
        Image.new("RGB", (256, 256), "red").save(png, "PNG")
        source = pm.TileSource(self.dir)
        with mock.patch.object(source, "_download", return_value=png.getvalue()) as download:
            source.get(1, 0, 0)
            source.get(1, 0, 0)
            self.assertEqual(download.call_count, 1)
        with mock.patch.object(pm, "CACHE_DAYS", -1), \
                mock.patch.object(source, "_download", side_effect=pm.MapError("offline")):
            self.assertEqual(source.get(1, 0, 0).getpixel((0, 0)), (255, 0, 0))
            with self.assertRaises(pm.MapError):
                source.get(1, 1, 1)


class MainTests(Base):
    def test_writes_map_and_replaces_old_one(self):
        photo(self.dir / "a.jpg", 44.1, 9.7)
        (self.dir / pm.OUTPUT_NAME).write_bytes(b"old")
        code, out = self.run_main(str(self.dir) + '"', FakeTiles())
        self.assertEqual(code, 0, out)
        with Image.open(self.dir / pm.OUTPUT_NAME) as image:
            self.assertEqual(max(image.size), pm.LONG_SIDE)
            r, g, b = image.getpixel((image.width // 2, image.height // 2))
            self.assertTrue(r > 200 and g < 60)
        self.assertEqual(len(list(self.dir.iterdir())), 2)

    def test_failure_keeps_old_map(self):
        photo(self.dir / "a.jpg", 44.1, 9.7)
        (self.dir / pm.OUTPUT_NAME).write_bytes(b"old")
        code, out = self.run_main(str(self.dir), FailingTiles())
        self.assertEqual(code, 1)
        self.assertIn("offline", out)
        self.assertEqual((self.dir / pm.OUTPUT_NAME).read_bytes(), b"old")

    def test_nothing_located(self):
        photo(self.dir / "a.jpg")
        code, out = self.run_main(str(self.dir), FakeTiles())
        self.assertEqual(code, 1)
        self.assertFalse((self.dir / pm.OUTPUT_NAME).exists())

    def test_missing_folder(self):
        self.assertEqual(self.run_main(str(self.dir / "nope"), FakeTiles())[0], 1)


if __name__ == "__main__":
    unittest.main()
