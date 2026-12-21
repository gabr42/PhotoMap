# PhotoMap Browser - design

Status: approved 2026-12-21. Items marked *(call)* were chosen by Claude, not requested by the user.

## Intent

Open a map, look at the places where I have been, and browse the photos taken there. It must be
easy to send to colleagues, who will use it on their own collections.

Main collection: a large album on a network share. Measured on 2026-12-21:

| | |
|---|---|
| JPG/HEIC photos | 76,258 in 3,957 folders, 207 GB |
| Listing all of them with size and date | 14 s (8 threads) |
| Reading GPS data | 25 photos/s (8 threads), so about 50 minutes for everything |
| Photos with GPS | 25% of a random sample of 800, so about 19,000 |

## Goals

1. All photos with a location, from a folder and its subfolders, on one zoomable map.
2. Nearby photos collapse into a circle with a count; circles split when zooming in.
3. Clicking a circle shows its photos in a side panel, next to the map.
4. Opens immediately from a database, except the first time.
5. Finds added, changed and removed photos without reading all photos again.
6. Photos without GPS automatically borrow a location from a photo taken close in time.
7. A colleague can unzip it and run it, without installing Python.

## Non-goals for this version

- Placing folders by hand, or suggesting places from folder names. The database must not prevent
  adding this later.
- Videos, raw files (RW2, DNG, ARW) and TIFF. *(call: same file types as PhotoMap today)*
- Search, date filter, editing, tagging. *(call)*
- Use from other computers over the network. *(call)*

## Must never happen

- A photo or its folder is changed. The program only reads there.
- The database is emptied because the network drive was offline.
- A borrowed location looks like a real one.
- Photos or the program can be reached from another computer or by another web site.

## Approaches considered

- **A. Python program with a local web server, packaged for Windows - chosen by the user.** Reuses
  the tested GPS code and handles HEIC. It is a folder of files, and Windows may warn because it
  is not signed.
- **B. The same in Delphi.** One small exe, but GPS code must be rewritten and HEIC needs an extra
  library or codec.
- **C. Scanner that writes a static HTML page.** Nothing runs while browsing, but it updates only
  when run again and all previews must be made in advance.

## What the user sees

    +--------------------------------------+---------------------------+
    | [+]                                  | 318 photos here       [x] |
    | [-]      (94)                        | newest first              |
    |                   ((318))            |                           |
    |                                      | 2025-08 Summer holiday 204|
    |     o12o                 (27)        | [photo] [photo] [photo]   |
    |                                      | [photo] [photo] [photo]   |
    | 19,000 on map, 57,000 without place  | 2022-05 Weekend trip   114|
    | Up to date  [Check now] [Folder...]  | [photo] [photo] [photo]   |
    +--------------------------------------+---------------------------+

- **Layout:** side panel, chosen by the user from three mockups. It is closed until a circle is
  clicked, and stays open while the map is moved, until another circle is clicked or it is closed.
- **Circles:** clicking never zooms; it always opens the panel. The mouse wheel and +/- zoom. A
  single photo is a small circle without a number.
- **Solid or hollow:** a circle is hollow only if every photo in it has a borrowed location.
  Borrowed photos also carry a small "approximate" label in the panel and in the large view.
- **Panel:** grouped by folder, newest folder first, by capture time inside a folder. Previews
  load only when scrolled into view.
- **Large view:** previous/next with buttons and arrow keys, Esc closes. Shows folder, file name
  and capture time.
- **Status line:** number on the map, number without a location, scan progress, unreadable files.
- **Start view:** zoomed to fit all photos; later starts restore the last position. *(call)*

## Database and updating

One SQLite file per photo folder in `%LOCALAPPDATA%\PhotoMap` *(call)*. For every photo: relative
path, size, modification date, capture time, state (GPS / no GPS / unreadable), real location, and
separately the borrowed location with the photo it came from.

On start, and on **Check now**:

1. The map opens from the database at once.
2. In the background all folders are listed with sizes and dates.
3. Only new photos, and photos whose size or date changed, are read.
4. Photos that are gone are removed from the database, with their previews.
5. The map is refreshed without losing its position.

Rules:

- If the main folder cannot be reached, nothing is removed and the status line says so. If one
  subfolder cannot be listed, the entries under it are kept.
- A moved or renamed photo (same size and date, old path gone) keeps its data and is not read again.
- Results are saved every few hundred photos, so an interrupted first scan continues where it
  stopped. The map fills in during the first scan.
- A file that could not be opened (network error, locked) is tried again at the next check. A
  damaged file is tried again only when it changes.

## Borrowed locations

- A photo without GPS takes the location of the photo **in the same folder** with real GPS whose
  capture time is closest, if the difference is at most **15 minutes** *(call)*.
- Only real locations are lent, never borrowed ones.
- Photos without a capture time neither lend nor borrow. File dates are not used.
- Times are compared as written by the cameras. A camera with a wrong clock can therefore borrow
  a wrong location or none; correcting clocks is out of scope.
- Calculated from the database, again for each folder where something changed. The status line
  reports how many photos were placed this way.

## How it is built

- Python, in new files beside `photomap.py`, reusing its GPS reading. The existing `photomap.cmd`
  and `_map_.png` output keep working unchanged.
- Web server from the Python standard library, on 127.0.0.1 only. Every request needs a random
  key created at start, and requests addressed to another host name are refused. Photos are
  requested by database number, never by path.
- Map page: Leaflet with the Leaflet.markercluster add-on, both shipped with the program.
- Map background: OpenStreetMap tiles loaded by the browser, with the required credit. Needs
  internet; the tile server sees the viewed area, never photos. The tile address is a setting, in
  case the group outgrows the free OSM service.
- Previews: about 320 pixels, correctly rotated, made on first view and kept in
  `%LOCALAPPDATA%\PhotoMap`. JPG is shown as the original in the large view; HEIC is converted.
- Packaging: PyInstaller folder build in a zip, with a build script and the licence texts of all
  included libraries. The HEIC library's licence terms must be checked before the zip is shared.

Starting and stopping *(call)*:

- `PhotoMap.exe` opens the last used folder; the first time it asks with a folder dialog.
  `PhotoMap.exe "<folder>"` opens that folder. **Folder...** on the page changes it.
- Starting it again while it runs opens the running one.
- It exits a few minutes after the last page is closed, but finishes a running scan first.

## Done when

- With an existing database, the circles for the main collection appear within 3 seconds of starting.
- A check with no changes reads no photo and takes about as long as listing the folders.
- Tests cover: added, changed, removed and moved photos; offline main folder and unreadable
  subfolder; interrupted scan; borrowing at and beyond the limit, and no borrowing from borrowed;
  refused requests without the key.
- Existing PhotoMap tests still pass.
- The zip runs on a Windows computer without Python, including a HEIC photo.

## Left to the builder

Table layout, module names, thread counts, colours and circle sizes, preview quality, how the
page learns about progress, log format.
