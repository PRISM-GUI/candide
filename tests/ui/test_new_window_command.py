import pathlib
import sys

from candide.ui.new_project import candide_command


def test_a_new_window_runs_this_python_with_candide(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert candide_command(pathlib.Path("/p")) == [sys.executable, "-m", "candide", str(pathlib.Path("/p"))]


def test_inside_an_appimage_a_new_window_starts_the_appimage_itself(monkeypatch):
    # the bundled python lives in the AppImage's mount, gone once the first window closes
    monkeypatch.setenv("APPIMAGE", "/home/u/Candide-x86_64.AppImage")
    assert candide_command(pathlib.Path("/p")) == ["/home/u/Candide-x86_64.AppImage", str(pathlib.Path("/p"))]
