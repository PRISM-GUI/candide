"""What git ignores is not the project's: no tool is asked for because of it, and pytest is not given its tests."""

import subprocess
import time

import pytest

from candide.core.build_system import languages_to_serve
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.project_setup import languages_of


def _written(root, *names):
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("")
    return root


@pytest.fixture
def opened(tmp_path):
    cores = []

    def open_it(*names, ignored="/out/\nscratch.tex\n", trusted=True):
        root = _written(tmp_path / "project", *names)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / ".gitignore").write_text(ignored)
        if trusted:
            Trust().trust(root)
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def _wait(true):
    until = time.monotonic() + 20
    while not true():
        assert time.monotonic() < until
        time.sleep(0.02)


def test_what_git_ignores_is_not_the_projects(opened):
    core = opened("a.py", "out/b.js", "out/deep/c.tex", "scratch.tex")

    assert core.own_files() == [".gitignore", "a.py"]
    assert "out/b.js" in core.workspace.files()
    assert set(languages_of(core)) == {"python"}
    assert "javascript" not in languages_to_serve(set(core.own_files()), core.languages)


def test_it_follows_the_files_and_what_is_ignored(opened):
    core = opened("a.py", "out/b.js")
    root = core.workspace.root

    _written(root, "out/new.js", "made/d.js", "e.py")
    _wait(lambda: "e.py" in core.own_files() and "made/d.js" in core.own_files())
    assert "out/new.js" not in core.own_files()

    (root / ".gitignore").write_text("/out/\n/made/\n")
    _wait(lambda: "made/d.js" not in core.own_files())


def test_a_folder_not_trusted_runs_no_git(opened):
    assert "out/b.js" in opened("a.py", "out/b.js", trusted=False).own_files()


def test_a_project_in_a_folder_that_is_ignored_itself_keeps_its_files(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("/scratch/\n")
    root = _written(tmp_path / "scratch", "a.py", "b/c.py")
    Trust().trust(root)
    core = open_workspace(root)
    try:
        assert core.own_files() == ["a.py", "b/c.py"]
    finally:
        core.close()


def test_pytest_is_not_given_the_tests_of_an_ignored_folder(opened):
    core = opened("test_a.py", "suite/lib/test_theirs.py", "suite/x.py", ignored="/suite/\n")

    assert core.tests._left_out() == ["suite"]
    assert core.tests._test_files() == ["test_a.py"]


def test_hardware_that_was_downloaded_makes_no_fpga_project(opened):
    core = opened("a.py", "suite/cells.v", ignored="/suite/\n")
    (core.workspace.root / "suite/cells.v").write_text("module cell(input a);\nendmodule\n")
    core.plugins_by_files.look()
    assert "fpga.simulate" not in core.commands
