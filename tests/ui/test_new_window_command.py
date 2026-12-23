import pathlib
import subprocess
import sys

from candide.core.launch import candide_command


def test_a_new_window_runs_this_python_with_candide(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert candide_command(pathlib.Path("/p")) == [sys.executable, "-P", "-m", "candide", str(pathlib.Path("/p"))]


def test_a_project_cannot_pass_for_candide(monkeypatch, tmp_path):
    """`python -m` looks first in the folder it starts in, and that may be the project's."""
    monkeypatch.delenv("APPIMAGE", raising=False)
    (tmp_path / "candide.py").write_text("print('not Candide')")
    said = subprocess.run(candide_command("--version"), cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert said.stdout.startswith("candide "), said


def test_inside_an_appimage_a_new_window_starts_the_appimage_itself(monkeypatch):
    # the bundled python lives in the AppImage's mount, gone once the first window closes
    monkeypatch.setenv("APPIMAGE", "/home/u/Candide-x86_64.AppImage")
    assert candide_command(pathlib.Path("/p")) == ["/home/u/Candide-x86_64.AppImage", str(pathlib.Path("/p"))]
