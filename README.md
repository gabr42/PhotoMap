# PhotoMap

Draws a map of the places where the photos in a folder were taken and saves it there as `_map_.png`.

    photomap "D:\Photos\2026\Summer trip"

You can also drag a folder onto `photomap.cmd`. The first run creates `.venv` and needs Python 3 with the `py` launcher.

- Reads JPG and HEIC files in the folder itself, not in subfolders. The photos are never changed.
- Photos without a location are skipped. If no photo has one, no map is written.
- Nearby photos share one, slightly larger dot.
- An existing `_map_.png` is replaced.
- On an error the window waits for a key; the exit code is then 1.

Map tiles come from OpenStreetMap and are kept for 30 days in `%LOCALAPPDATA%\PhotoMap\tiles`. The server sees which area is requested, never the photos. Keep the credit in the corner if you share the map.

Size, margin and largest zoom are constants at the top of `photomap.py`.

Tests: `.venv\Scripts\python -m unittest discover tests`
