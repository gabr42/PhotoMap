"""The .cmd files, with a small program in place of PhotoMap that notes its arguments."""
import json
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from helpers import TempDirCase

PROJECT = Path(__file__).resolve().parent.parent
NOTE = """import json, os, sys
from pathlib import Path
note = Path(__file__).with_name("note.json")
note.with_suffix(".part").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
os.replace(note.with_suffix(".part"), note)
"""


@unittest.skipUnless((PROJECT / ".venv" / "installed.txt").exists(), "needs .venv")
class LauncherTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.here = self.dir / "Photo Map!"
        scripts = self.here / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        for name in ("python.exe", "pythonw.exe"):
            shutil.copy(PROJECT / ".venv" / "Scripts" / name, scripts)
        shutil.copy(PROJECT / ".venv" / "pyvenv.cfg", self.here / ".venv")
        for name in ("requirements.txt", ".venv/installed.txt"):
            (self.here / name).write_text("same")
        for name in ("photomap.py", "photomap_browser.py"):
            (self.here / name).write_text(NOTE)
        for name in ("photomap.cmd", "photomap-browser.cmd", "photomap-quit.cmd"):
            shutil.copy(PROJECT / name, self.here)

    def start(self, name, arguments):
        """Runs the command line that Explorer makes for a dropped folder."""
        note = self.here / "note.json"
        note.unlink(missing_ok=True)
        done = subprocess.run(f'cmd /c ""{self.here / name}" {arguments}"', cwd=self.dir,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        end = time.monotonic() + 10
        while not note.exists() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return json.loads(note.read_text(encoding="utf-8"))

    def test_dropped_folder(self):
        for launcher in ("photomap.cmd", "photomap-browser.cmd"):
            for folder in ("plain", "with space", "R&B", "Rock & roll", "a^b", "50%!", "a,b;c=(d)"):
                path = self.dir / folder
                path.mkdir(exist_ok=True)
                quoted = f'"{path}"' if " " in str(path) else str(path)     # like Explorer
                with self.subTest(launcher=launcher, folder=folder):
                    self.assertEqual(self.start(launcher, quoted), [str(path)])

    def test_other_arguments_are_passed_on(self):
        for launcher in ("photomap.cmd", "photomap-browser.cmd"):
            with self.subTest(launcher):
                self.assertEqual(self.start(launcher, ""), [])
                self.assertEqual(self.start(launcher, '"C:\\not there"'), ["C:\\not there"])

    def test_quit(self):
        self.assertEqual(self.start("photomap-quit.cmd", ""), ["--quit"])


if __name__ == "__main__":
    unittest.main()
