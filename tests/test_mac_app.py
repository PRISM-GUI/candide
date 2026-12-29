"""Candide.app started as the Finder does: the folder chosen in its start window opens."""

import os
import pathlib
import shutil
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="needs a Mac")

ROOT = pathlib.Path(__file__).parent.parent
RELEASED = "https://github.com/PRISM-GUI/candide/releases/latest/download/Candide-arm64.dmg"
# The start window, in which someone picks the folder a moment after it shows.
CHOOSES = """
import pathlib, sys, threading
from candide.ui import start_window
made = start_window.StartWindow.__init__
def and_choose(self, *args, **named):
    made(self, *args, **named)
    threading.Timer(3, lambda: self.post(lambda: self.open(pathlib.Path({folder!r})))).start()
start_window.StartWindow.__init__ = and_choose
from candide.__main__ import main
main([])
"""
WINDOWS = """
import CoreGraphics
for one in CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as! [[String: Any]] {
    print(one["kCGWindowOwnerPID"]!, one["kCGWindowOwnerName"] ?? "", one["kCGWindowName"] ?? "", one["kCGWindowBounds"]!)
}
"""


def _made_here(place):
    """The app with the Python of the tests."""
    app = place / "Candide.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Resources").mkdir()
    (app / "Contents/Resources/python").symlink_to(sys.prefix)
    plist = (ROOT / "packaging/macos/Info.plist.in").read_text()
    (app / "Contents/Info.plist").write_text(plist.replace("@VERSION@", "0").replace("@MIN_MACOS@", "11.0"))
    shutil.copy(ROOT / "packaging/macos/launcher.sh", app / "Contents/MacOS/Candide")
    return app


def _released(place):
    subprocess.run(["curl", "-fLsS", "-o", place / "c.dmg", RELEASED], check=True)
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-mountpoint", place / "disk", place / "c.dmg"], check=True, capture_output=True)
    try:
        shutil.copytree(place / "disk/Candide.app", place / "Candide.app", symlinks=True)
    finally:
        subprocess.run(["hdiutil", "detach", place / "disk"], check=True, capture_output=True)
    return place / "Candide.app"


def _looked(place):
    (place / "windows.swift").write_text(WINDOWS)
    return subprocess.run(["swift", place / "windows.swift"], capture_output=True, text=True).stdout


@pytest.mark.timeout(400)
@pytest.mark.parametrize("app_of", [_made_here, _released])
def test_the_folder_chosen_in_the_start_window_opens(tmp_path, app_of):
    app, log = app_of(tmp_path), tmp_path / "log.txt"
    project = tmp_path / "chosen-project"
    project.mkdir()
    (project / "a.py").write_text("x = 1\n")
    (tmp_path / "chooses.py").write_text(CHOOSES.format(folder=str(project)))
    launcher = app / "Contents/MacOS/Candide"
    said = launcher.read_text()
    assert said.count('-I -m candide "$@"') == 1
    launcher.write_text(said.replace('-I -m candide "$@"', f'-I "{tmp_path / "chooses.py"}" > "{log}" 2>&1'))
    launcher.chmod(0o755)

    subprocess.run(["open", "-n", app], check=True)
    seen, end = "", time.monotonic() + 90
    while "chosen-project" not in seen and time.monotonic() < end:
        time.sleep(3)
        seen = _looked(tmp_path)
    running = subprocess.run(["ps", "-axo", "pid,ppid,stat,command"], capture_output=True, text=True).stdout
    ours = [line for line in running.splitlines() if str(tmp_path) in line and "swift" not in line]
    print("LOG", log.read_text() if log.exists() else "none", "WINDOWS", seen, "PROCESSES", *ours, sep="\n")
    print(subprocess.run(["lsappinfo", "list"], capture_output=True, text=True).stdout[-3000:])
    for line in ours:
        os.kill(int(line.split()[0]), 15)
    assert "chosen-project" in seen
