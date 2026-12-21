"""Small previews with a disk cache, and photos in a form the browser can show."""
import io
import threading
from pathlib import Path

from PIL import Image, ImageOps

SIZE = 320
CONVERSIONS = 4     # at once; large photos need a lot of memory


def _jpeg(image, quality):
    out = io.BytesIO()
    ImageOps.exif_transpose(image).convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


class Previews:
    def __init__(self, cache_dir):
        self._dir = Path(cache_dir)
        self._slots = threading.Semaphore(CONVERSIONS)

    def _cache_path(self, photo):
        return self._dir / f"{photo.id}-{photo.mtime_ns}.jpg"

    def preview(self, photo, path):
        cached = self._cache_path(photo)
        try:
            return cached.read_bytes()
        except FileNotFoundError:
            pass
        with self._slots, Image.open(path) as image:
            image.draft("RGB", (SIZE * 2, SIZE * 2))  # decodes a large JPG at reduced size
            image.thumbnail((SIZE, SIZE))
            data = _jpeg(image, 80)
        self._dir.mkdir(parents=True, exist_ok=True)
        part = cached.with_suffix(f".{threading.get_ident()}.part")
        part.write_bytes(data)
        try:
            part.replace(cached)
        except PermissionError:  # another request is reading the same new preview
            part.unlink(missing_ok=True)
        return data

    def full(self, photo, path):
        """Returns (data, content type)."""
        if Path(photo.name).suffix.lower() in (".jpg", ".jpeg"):
            return Path(path).read_bytes(), "image/jpeg"
        with self._slots, Image.open(path) as image:
            return _jpeg(image, 92), "image/jpeg"

    def drop(self, photos):
        for photo in photos:
            try:
                self._cache_path(photo).unlink(missing_ok=True)
            except PermissionError:  # just being shown; a leftover preview does no harm
                pass
