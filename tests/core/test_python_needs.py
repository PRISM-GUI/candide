import os

import pytest

from candide.core import python_needs
from candide.core.python_env import creation, is_making, read_project
from candide.core.python_needs import Installed, is_outdated, needs_of, read_note, write_note

PROJECT = """[project]
name = "demo"
version = "{version}"
dependencies = [{needs}]
[build-system]
requires = []
build-backend = "hatchling.build"
"""


@pytest.fixture
def made(tmp_path):
    """A project and its environment, made at time 100 with what the project asked for."""
    _write(tmp_path, "'numpy'", at=50)
    packages = tmp_path / ".venv" / "lib" / "python3.14" / "site-packages"
    packages.mkdir(parents=True)
    os.utime(packages, (100, 100))
    write_note(tmp_path / ".venv", Installed(needs_of(tmp_path, read_project(tmp_path)), ("dev",), True))
    return tmp_path


def _write(root, needs, *, at, version="1"):
    (root / "pyproject.toml").write_text(PROJECT.format(needs=needs, version=version))
    os.utime(root / "pyproject.toml", (at, at))


def _outdated(root):
    return is_outdated(root, root / ".venv", read_project(root))


def test_other_dependencies_make_the_environment_outdated_until_something_is_installed(made):
    assert not _outdated(made)
    _write(made, "'numpy', 'scipy'", at=200)
    assert _outdated(made)
    os.utime(made / ".venv" / "lib" / "python3.14" / "site-packages", (300, 300))
    assert not _outdated(made)


def test_what_is_not_a_dependency_does_not_count(made):
    _write(made, "'numpy'", at=200, version="2")
    assert not _outdated(made)


def test_editing_setup_cfg_alone_makes_the_environment_outdated(made):
    _settings(made, "numpy", at=60)
    write_note(made / ".venv", Installed(needs_of(made, read_project(made)), ("dev",), True))
    assert not _outdated(made)
    _settings(made, "scipy", at=200)
    assert _outdated(made)


def _settings(root, needs, *, at):
    (root / "setup.cfg").write_text(f"[options]\ninstall_requires =\n    {needs}\n")
    os.utime(root / "setup.cfg", (at, at))


def test_a_lock_file_and_requirements_count(made, tmp_path_factory):
    (made / "uv.lock").write_text("one")
    assert _outdated(made)
    other = tmp_path_factory.mktemp("other")
    (other / "requirements.txt").write_text("numpy")
    before = needs_of(other, read_project(other))
    (other / "requirements.txt").write_text("scipy")
    assert needs_of(other, read_project(other)) != before


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"needs": "a", "include": 3, "itself": true}'])
def test_an_environment_without_a_note_that_can_be_read_is_never_outdated(made, text):
    (made / ".venv" / "candide-needs.json").write_text(text)
    _write(made, "'scipy'", at=200)
    assert read_note(made / ".venv") is None and not _outdated(made)


@pytest.mark.parametrize("uv", ["/usr/bin/uv", None])
def test_only_the_first_command_makes_the_environment(made, uv):
    (made / ".venv" / "pyvenv.cfg").touch()
    commands = creation(made, read_project(made), uv=uv)
    assert [is_making(command) for command in commands] == [True, False]


def test_what_a_requirements_file_includes_counts(tmp_path):
    (tmp_path / "deep").mkdir()
    (tmp_path / "requirements.txt").write_text("numpy\n-r deep/more.txt  # and\n--constraint=pins.txt\n-r ../outside.txt\n")
    (tmp_path / "deep" / "more.txt").write_text("-rlast.txt\n-r ../requirements.txt\n")
    (tmp_path.parent / "outside.txt").write_text("evil")
    said = [needs_of(tmp_path, read_project(tmp_path))]
    for name in ("deep/last.txt", "pins.txt", "deep/more.txt"):
        (tmp_path / name).write_text("-r last.txt\nscipy")
        said.append(needs_of(tmp_path, read_project(tmp_path)))
    assert len(set(said)) == 4
    (tmp_path.parent / "outside.txt").write_text("other")
    assert needs_of(tmp_path, read_project(tmp_path)) == said[-1]


@pytest.mark.parametrize("first, included", [(1, 4), (1, 50), (5, 50), (9, 50)])
def test_only_so_many_requirements_files_are_read(tmp_path, monkeypatch, first, included):
    monkeypatch.setattr(python_needs, "_MOST_FILES", 5)
    names = [f"requirements-{n}.txt" for n in range(first)]
    for name in names:
        (tmp_path / name).write_text("".join(f"-r {name}-{n}.txt\n" for n in range(included)))
    files = python_needs.with_included(tmp_path, [tmp_path / name for name in names])
    assert len(files) == len(set(files)) == 5


def test_a_requirements_file_is_no_place_for_megabytes(tmp_path):
    (tmp_path / "requirements.txt").write_text("-r more.txt\n" + "#" * 2_000_000)
    assert [path.name for path in python_needs.with_included(tmp_path, [tmp_path / "requirements.txt"])] == ["requirements.txt"]
    (tmp_path / "uv.lock").write_text("#" * 2_000_000)
    assert len(python_needs._read(tmp_path / "uv.lock")) == 2_000_000
