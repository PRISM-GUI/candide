import pathlib
import time

import pytest

from candide.core.workspace import BuildFolder, Workspace


def test_files_skip_vcs_caches_and_build_folders(tmp_path: pathlib.Path):
    (tmp_path / "a.py").write_text("")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text("")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "c.pyc").write_text("")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "d.py").write_text("")
    (tmp_path / "builddir" / "meson-info").mkdir(parents=True)
    (tmp_path / "builddir" / "out.o").write_text("")

    assert Workspace(tmp_path).files() == ["a.py", "sub/b.py"]


@pytest.mark.timeout(10)
def test_a_new_file_is_reported_by_watch(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        deadline = time.monotonic() + 8
        while not seen and time.monotonic() < deadline:
            (tmp_path / "new.py").write_text("x = 1")
            time.sleep(0.1)
    finally:
        workspace.stop()

    assert any("new.py" in paths for paths in seen)


def test_active_build_starts_empty_and_notifies_on_change(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[BuildFolder | None] = []
    workspace.observe_build(seen.append)
    folder = BuildFolder(tmp_path / "builddir", "builddir", None, [])

    assert workspace.active_build is None

    workspace.set_active_build(folder)
    assert workspace.active_build is folder

    workspace.set_active_build(None)
    assert seen == [folder, None]
