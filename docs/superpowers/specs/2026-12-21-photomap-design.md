# PhotoMap - design (approved 2026-12-21)

**Intent:** point a tool at an album folder and get `_map_.png` in it, so the owner can see where the trip was.

## Behaviour
- Usage: `photomap "<folder>"`, or drag the folder onto `photomap.cmd`. The first run creates the venv.
- Input: JPG/JPEG and HEIC in that folder, not subfolders. Files are only read.
- Photos without GPS are skipped and counted. If none have GPS: message, no file written.
- The map is fitted to every located photo, including those taken en route.
- Markers: red dots, white outline, no numbers. Dots that would overlap merge into one, slightly larger for more photos.
- About 1600 px on the long side, shaped to the trip, with a margin; zoom capped so a single-place album shows the surrounding town.
- Output `_map_.png` replaces the one from an earlier run.
- OpenStreetMap tiles, cached locally, credit in the corner.

**Non-goals:** manual placement, counts, route lines, ARW, video, interactive map.

## Approaches
1. **Pillow + own small tile downloader - picked:** few dependencies, full control over markers.
2. `staticmap` library: less code, but clustering still ours, and depends on a small third-party package.
3. HTML map captured by a headless browser: best styling, but needs a whole browser.

## Left to the builder
Module layout, marker sizes, cache location, exit codes.
