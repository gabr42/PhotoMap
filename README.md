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

## All photos in the browser

    photomap-browser "D:\Photos"

Shows the photos of a folder and all its subfolders on one map in your browser. Photos taken close together form a circle with their number; zoom in to split it, click it to see the photos, and click it again to close them.

- The first time, every photo has to be read. The map fills in meanwhile, and you can stop and continue later. After that the map opens at once, and only new and changed photos are read, at every start and with **Check now**.
- Without a folder it opens the last one, or asks for it.
- A photo without a location borrows it from the nearest photo in the same folder taken at most 15 minutes apart. These photos are marked "approximate", and circles with only such photos are hollow.
- Photos that are only online (OneDrive and similar) are counted, but not read, because Windows would download them.
- The photos are never changed. The database and previews are in `%LOCALAPPDATA%\PhotoMap`; delete that folder to start from scratch.
- Only your computer can open the page. OpenStreetMap sees which area you look at, never the photos.
- **Quit** on the page ends the program at once, and so does `photomap-quit.cmd` (`PhotoMap.exe --quit` in the zip); a check that is running continues at the next start.
- The program ends by itself about 5 minutes after the page is closed. A tab that the browser unloads to save memory counts as closed; start PhotoMap again then.

### For others, without Python

`build.cmd` makes `dist/PhotoMap.zip`: unzip it and start `PhotoMap.exe`. Windows may warn that the program is not signed. The zip contains GPL parts (the HEIC library); its `licences` folder must stay with it.

## Development

Tests: `.venv\Scripts\python -m unittest discover tests`. Before giving a zip to others, also run the manual tests in `docs/manual-tests.md`.

PhotoMap is under the MIT licence, see `LICENSE`.
