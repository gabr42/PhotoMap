"""Second half of build.cmd: adds the licences and README.txt to the program and zips it."""
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path

HERE = Path(__file__).resolve().parent
README = """PhotoMap - all your photos on a map

Start:      unzip the whole folder, then start PhotoMap.exe and choose your photo folder.
            The map opens in your browser.
First time: every photo has to be read, which can take a long time for a large collection.
            The map fills in meanwhile. You can close the page and continue later.

Windows may warn about an unknown publisher, because the program is not signed.
Choose "More info" and then "Run anyway" if you trust the person who sent it to you.

Photos that are only online (OneDrive and similar) are not read, because Windows would download
them.

Your photos are never changed and never leave your computer. The map background comes from
OpenStreetMap, which sees the area you look at.

PhotoMap ends by itself about 5 minutes after you close the page. To end it at once, click
Quit on the page, or start "Quit PhotoMap.cmd".

Remove:     delete this folder and %LOCALAPPDATA%\\PhotoMap (database and previews).

Licences are in the folder "licences". Source code: https://github.com/gabr42/PhotoMap
"""

QUIT = """@echo off
rem Ends a running PhotoMap.
"%~dp0PhotoMap.exe" --quit
"""


def main():
    program = HERE / "dist" / "PhotoMap"
    target = program / "licences"
    shutil.copytree(HERE / "licences", target, dirs_exist_ok=True)
    shutil.copy(HERE / "LICENSE", target / "PhotoMap.txt")
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", target / "Python.txt")
    for file in (HERE / "browser" / "web" / "vendor").glob("LICENSE*"):
        shutil.copy(file, target / file.name)
    for name in ("pillow", "pillow_heif", "pyinstaller"):
        files = [f for f in distribution(name).files if "licenses" in f.parts]
        if not files:
            raise SystemExit(f"No licence files found for {name}")
        for file in files:
            shutil.copy(file.locate(), target / f"{name}-{file.name}")
    (program / "README.txt").write_text(README, encoding="utf-8")
    (program / "Quit PhotoMap.cmd").write_text(QUIT, encoding="ascii", newline="\r\n")
    print("Written", shutil.make_archive(str(program), "zip", program.parent, program.name))


if __name__ == "__main__":
    main()
