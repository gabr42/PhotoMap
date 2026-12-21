"""PhotoMap in the browser: all photos of a folder tree on one map."""
from PIL import Image

# Panoramas can exceed Pillow's default limit, which protects against hostile
# files. These are the user's own photos.
Image.MAX_IMAGE_PIXELS = 1_000_000_000
