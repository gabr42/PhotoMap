"""Creates a demo album: python tests/make_demo.py <new folder>"""
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from helpers import make_photo

# folder, first day, latitude, longitude, spread in degrees, number of photos
TRIPS = [
    ("2025/2025-08 Holiday in Istria", datetime(2025, 8, 1), 45.08, 13.64, 0.08, 120),
    ("2024/2024-05 Vienna", datetime(2024, 5, 3), 48.21, 16.37, 0.03, 70),
    ("2023/2023-07 Genova", datetime(2023, 7, 9), 44.41, 8.93, 0.05, 60),
    ("2022/2022-10 Ljubljana", datetime(2022, 10, 1), 46.05, 14.51, 0.02, 40),
    ("2021/Žusterna #1 &lt;b&gt; 100%", datetime(2021, 7, 1), 45.547, 13.713, 0.002, 8),
    ("2020/One photo", datetime(2020, 2, 2), 46.36, 14.09, 0, 1),
]


def draw(path, text, color, **exif):
    make_photo(path, size=(1600, 1200), **exif)
    with Image.open(path) as image:
        data, fmt = image.getexif(), image.format
        image = Image.new("RGB", image.size, color)
    ImageDraw.Draw(image).text((800, 600), text, "white", ImageFont.load_default(300), "mm")
    image.save(path, fmt, exif=data)


def make(root):
    rng = random.Random(1)
    for folder, day, lat, lon, spread, count in TRIPS:
        color = tuple(rng.randrange(40, 170) for _ in range(3))
        for i in range(count):
            place = {"lat": lat + rng.gauss(0, spread), "lon": lon + rng.gauss(0, spread)}
            if i % 6 == 5:      # a camera without GPS, five minutes after the phone
                place = {}
            heic = i == 3
            draw(root / folder / f"IMG_{i:03}.{'heic' if heic else 'jpg'}", str(i), color,
                 taken=day + timedelta(hours=i // 6 * 3, minutes=i % 6 * 5),
                 fmt="HEIF" if heic else "JPEG", **place)
    # no GPS and nobody to borrow from; a damaged photo that is still on the map is not possible
    draw(root / "2019 Scans" / "scan.jpg", "scan", "#555555")
    (root / "2019 Scans" / "damaged.jpg").write_bytes(b"this is not a photo")


if __name__ == "__main__":
    make(Path(sys.argv[1]))
