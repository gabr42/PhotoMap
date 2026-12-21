"""Draws _map_.png with the locations of all photos in a folder."""
import io
import math
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFont
from pillow_heif import register_heif_opener

register_heif_opener()

OUTPUT_NAME = "_map_.png"
EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif"}
TILE = 256
LONG_SIDE = 1600
MIN_SHORT_SIDE = 900
MARGIN = 80
MAX_ZOOM = 15          # a single-place album still shows about 5 km around it
MAX_LATITUDE = 85.0    # limit of the web map projection
CACHE_DAYS = 30
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "PhotoMap/1.0 (personal photo album map script)"
CREDIT = "\u00a9 OpenStreetMap contributors"
GPS_IFD = 0x8825
EXIF_IFD = 0x8769
DATE_TIME_ORIGINAL = 0x9003


class MapError(Exception):
    """A problem to report to the user without a stack trace."""


class CannotOpen(Exception):
    """The file could not be read now (network, lock); it may be fine later."""


class PhotoInfo(NamedTuple):
    taken: datetime | None
    location: tuple[float, float] | None


class View(NamedTuple):
    zoom: int
    left: int      # world pixel coordinates at this zoom
    top: int
    width: int
    height: int


# --- photos ---

def _degrees(dms, ref, negative_ref):
    value = sum(float(part) / 60 ** i for i, part in enumerate(dms))
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    return -value if ref.strip("\0 ").upper() == negative_ref else value


def _location(exif):
    gps = exif.get_ifd(GPS_IFD)
    try:
        lat = _degrees(gps[2], gps[1], "S")
        lon = _degrees(gps[4], gps[3], "W")
    except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
        return None
    # Cameras without a GPS fix write 0,0 or 0/0 values
    if not (math.isfinite(lat) and math.isfinite(lon)) or (lat == 0 and lon == 0):
        return None
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return lat, lon


def _taken(exif):
    text = exif.get_ifd(EXIF_IFD).get(DATE_TIME_ORIGINAL)
    if isinstance(text, bytes):
        text = text.decode("ascii", "ignore")
    try:
        return datetime.strptime(text.strip("\0 "), "%Y:%m:%d %H:%M:%S")
    except (AttributeError, ValueError):
        return None


def read_location(path):
    """Returns (lat, lon), or None if the photo has no usable location."""
    with Image.open(path) as image:
        return _location(image.getexif())


def read_photo(path):
    """Returns PhotoInfo; raises CannotOpen, or another exception for a damaged photo."""
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            return PhotoInfo(_taken(exif), _location(exif))
    except OSError as error:
        if error.errno is None:  # Pillow's own errors: not a photo, truncated
            raise
        raise CannotOpen(f"Cannot open {path}: {error}") from error


def scan_folder(folder):
    """Returns (points, number without location, names of unreadable files)."""
    files = sorted(f for f in Path(folder).iterdir()
                   if f.suffix.lower() in EXTENSIONS and f.is_file())

    def read(path):
        try:
            return read_location(path)
        except Exception as error:  # one damaged photo must not stop the map
            return f"{path.name}: {error}"

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(read, files))
    points = [r for r in results if isinstance(r, tuple)]
    return points, results.count(None), [r for r in results if isinstance(r, str)]


# --- geometry ---

def project(lat, lon, zoom):
    """Web Mercator: position in world pixels at the given zoom."""
    size = TILE * 2 ** zoom
    lat = math.radians(max(-MAX_LATITUDE, min(MAX_LATITUDE, lat)))
    return ((lon + 180) / 360 * size,
            (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * size)


def unwrap(points):
    """Shifts longitudes so a trip across the 180 degree meridian stays together."""
    lons = sorted({lon for _, lon in points})
    gaps = [(b - a, b) for a, b in zip(lons, lons[1:])]
    widest, start = max(gaps, default=(0, 0))
    if widest <= 180:
        return points
    return [(lat, lon if lon >= start else lon + 360) for lat, lon in points]


def choose_view(points):
    """Largest zoom at which all points fit; expects unwrapped points."""
    for zoom in range(MAX_ZOOM, -1, -1):
        xs, ys = zip(*(project(lat, lon, zoom) for lat, lon in points))
        need_w = max(xs) - min(xs) + 2 * MARGIN
        need_h = max(ys) - min(ys) + 2 * MARGIN
        if max(need_w, need_h) <= LONG_SIDE:
            break
    scale = LONG_SIDE / max(need_w, need_h)
    width = max(MIN_SHORT_SIDE, round(need_w * scale))
    height = max(MIN_SHORT_SIDE, round(need_h * scale))
    return View(zoom, round((min(xs) + max(xs) - width) / 2),
                round((min(ys) + max(ys) - height) / 2), width, height)


def marker_radius(count):
    return min(16.0, 8 + 1.2 * math.log2(count))


def merge_markers(pixels):
    """Merges markers until none overlap; returns [(x, y, count)]."""
    pending = {}
    for x, y in pixels:  # photos on the same pixel go together at once
        key = round(x), round(y)
        pending[key] = pending.get(key, 0) + 1
    todo = [(x, y, n) for (x, y), n in sorted(pending.items())]
    done = []
    while todo:
        x, y, n = todo.pop()
        for i, (ox, oy, on) in enumerate(done):
            if math.hypot(x - ox, y - oy) < marker_radius(n) + marker_radius(on):
                del done[i]
                total = n + on
                # the merged marker may touch others, so it is checked again
                todo.append(((x * n + ox * on) / total,
                             (y * n + oy * on) / total, total))
                break
        else:
            done.append((x, y, n))
    return done


# --- map ---

class TileSource:
    """OpenStreetMap tiles with a disk cache."""

    def __init__(self, cache_dir):
        self.cache_dir = Path(cache_dir)

    def _download(self, z, x, y):
        request = urllib.request.Request(TILE_URL.format(z=z, x=x, y=y),
                                         headers={"User-Agent": USER_AGENT})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return response.read()
            except OSError as error:
                if attempt == 2 or getattr(error, "code", 500) < 500:
                    raise MapError(f"Cannot download map tile {z}/{x}/{y}: {error}") from error
                time.sleep(1 + attempt)

    def get(self, z, x, y):
        path = self.cache_dir / str(z) / str(x) / f"{y}.png"
        cached = path.exists()
        if not cached or time.time() - path.stat().st_mtime > CACHE_DAYS * 86400:
            try:
                data = self._download(z, x, y)
                tile = Image.open(io.BytesIO(data)).convert("RGB")
            except (MapError, OSError) as error:
                if not cached:
                    if isinstance(error, MapError):
                        raise
                    raise MapError(f"Map tile {z}/{x}/{y} is not an image: {error}") from error
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                part = path.with_suffix(f".{os.getpid()}.part")
                part.write_bytes(data)
                part.replace(path)
                return tile
        try:
            return Image.open(path).convert("RGB")
        except OSError as error:
            raise MapError(f"Damaged map cache file, delete it and retry: {path}: {error}") from error


def draw_background(view, tiles):
    image = Image.new("RGB", (view.width, view.height), "#dddddd")
    count = 2 ** view.zoom
    cells = [(tx, ty)
             for tx in range(view.left // TILE, (view.left + view.width - 1) // TILE + 1)
             for ty in range(view.top // TILE, (view.top + view.height - 1) // TILE + 1)
             if 0 <= ty < count]
    with ThreadPoolExecutor(2) as pool:  # keep the load on the OSM servers low
        loaded = pool.map(lambda c: tiles.get(view.zoom, c[0] % count, c[1]), cells)
        for (tx, ty), tile in zip(cells, loaded):
            image.paste(tile, (tx * TILE - view.left, ty * TILE - view.top))
    return image


def draw_marker(image, x, y, radius):
    """Red dot with a white outline, drawn at 4x size for smooth edges."""
    half = math.ceil(radius) + 2
    left, top = math.floor(x) - half, math.floor(y) - half
    size = 2 * half + 1
    big = Image.new("RGBA", (size * 4, size * 4), (255, 255, 255, 0))
    cx, cy = (x - left) * 4, (y - top) * 4
    draw = ImageDraw.Draw(big)
    for r, color in ((radius, "#7a0010"), (radius - 0.8, "white"), (radius - 3, "#e0162b")):
        draw.ellipse((cx - r * 4, cy - r * 4, cx + r * 4, cy + r * 4), fill=color)
    dot = big.resize((size, size), Image.Resampling.LANCZOS)
    image.paste(dot, (left, top), dot)


def draw_credit(image):
    draw = ImageDraw.Draw(image, "RGBA")
    font = ImageFont.load_default(size=14)
    corner = (image.width - 6, image.height - 5)
    box = draw.textbbox(corner, CREDIT, font=font, anchor="rb")
    draw.rectangle((box[0] - 6, box[1] - 4, image.width, image.height), fill=(255, 255, 255, 210))
    draw.text(corner, CREDIT, font=font, fill="#333333", anchor="rb")


def render(points, tiles):
    points = unwrap(points)
    view = choose_view(points)
    image = draw_background(view, tiles)
    pixels = []
    for lat, lon in points:
        x, y = project(lat, lon, view.zoom)
        pixels.append((x - view.left, y - view.top))
    for x, y, count in merge_markers(pixels):
        draw_marker(image, x, y, marker_radius(count))
    draw_credit(image)
    return image


# --- command line ---

def default_cache_dir():
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".cache"
    return Path(base) / "PhotoMap" / "tiles"


def make_map(folder, tiles):
    if not folder.is_dir():
        raise MapError(f"Folder not found: {folder}")
    points, skipped, unreadable = scan_folder(folder)
    for problem in unreadable:
        print(f"Cannot read {problem}")
    print(f"{len(points)} photos with a location, {skipped} without, {len(unreadable)} unreadable")
    if not points:
        raise MapError("No photo has a location, no map written.")
    image = render(points, tiles)
    output = folder / OUTPUT_NAME
    part = folder / (OUTPUT_NAME + ".part")
    try:
        image.save(part, "PNG", optimize=True)
        part.replace(output)
    finally:
        part.unlink(missing_ok=True)
    print(f"Written {output}")


def main(argv):
    if len(argv) != 1:
        print('Usage: photomap "<folder with photos>"')
        return 2
    # "C:\folder\" arrives with a stray quote at the end
    folder = Path(argv[0].rstrip('"'))
    try:
        make_map(folder, TileSource(default_cache_dir()))
    except (MapError, OSError) as error:
        print(f"Error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main(sys.argv[1:]))
