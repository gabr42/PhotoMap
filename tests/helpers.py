"""Shared test helpers: generated photos and a temporary folder."""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import photomap as pm

EXIF_IFD = 0x8769
DATE_TIME_ORIGINAL = 0x9003
ORIENTATION = 0x0112


def _dms(value):
    value = abs(value)
    return int(value), int(value * 60 % 60), value * 3600 % 60


def make_photo(path, lat=None, lon=None, taken=None, fmt="JPEG", size=(64, 64), orientation=None):
    """taken is a datetime, or a raw string to test bad values."""
    exif = Image.Exif()
    if orientation is not None:
        exif[ORIENTATION] = orientation
    if taken is not None:
        if isinstance(taken, datetime):
            taken = taken.strftime("%Y:%m:%d %H:%M:%S")
        exif[EXIF_IFD] = {DATE_TIME_ORIGINAL: taken}
    if lat is not None:
        exif[pm.GPS_IFD] = {1: "S" if lat < 0 else "N", 2: _dms(lat),
                            3: "W" if lon < 0 else "E", 4: _dms(lon)}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "#4080c0").save(path, fmt, exif=exif)
    return path


class TempDirCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
