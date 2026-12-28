"""What a project says to pytest in its own files: how its files of tests are named, and where Django's settings are; and what pytest is
told of them when it says nothing."""

from __future__ import annotations

import configparser
import fnmatch
import glob
import itertools
import os
import pathlib
import re
import shlex
from collections.abc import Callable, Collection, Iterable

from candide.core import django_project
from candide.core.files import read_regular
from candide.core.python_env import pyproject_of
from candide.core.python_folder import python_folder
from candide.core.workspace import is_vendored

USUAL = ("test_*.py", "*_test.py")  # what pytest looks for
_ALONE = ("tests.py", "*_tests.py")  # what many a project, a Django application above all, calls its only file of tests
_HAS_A_TEST = re.compile(r"^(?:[ \t]*(?:async )?def test|class \w*Test)", re.MULTILINE)
_DJANGO = "DJANGO_SETTINGS_MODULE"
_SETS_DJANGO_UP = re.compile(rf"{_DJANGO}|settings\.configure\(")
_MOST_BYTES = 1_000_000
_MOST_NAMED = 40  # files in one command
_MOST_READ = 200


def text_of(path: pathlib.Path) -> str:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return ""


def named_as_tests(root: pathlib.Path) -> Callable[[str], bool]:
    """What the project calls its files of tests: its own words, else the usual names and `tests.py`."""
    patterns = _names_said(root) or (*USUAL, *_ALONE)
    return lambda file: file.endswith(".py") and _is_named(file, patterns)


def imported_in_one_python(root: pathlib.Path, files: Collection[str]) -> bool:
    """The project's own settings say that its tests are taken in by one Python: it says where they are (`testpaths`), or
    that it imports them by their names (`--import-mode=importlib`). `files`: the project's; pytest leaves out paths that are not there."""
    paths = _said(root, "testpaths")
    if any(_is_there(path, files) for path in (paths if isinstance(paths, list) else str(paths).split()) if isinstance(path, str)):
        return True
    said = _said(root, "addopts")
    options = " ".join(map(str, said)) if isinstance(said, list) else str(said)
    return "--import-mode=importlib" in options.replace("--import-mode ", "--import-mode=")


def _is_there(path: str, files: Collection[str]) -> bool:
    path = path.removeprefix("./").rstrip("/")
    return path in ("", ".") or any(character in path for character in "*?[") or any(file == path or file.startswith(f"{path}/") for file in files)


def _is_named(file: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(pathlib.PurePosixPath(file).name, each) for each in patterns)


def python_files_option(root: pathlib.Path, files: Iterable[str]) -> list[str]:
    """For a project with tests in a `tests.py`, which pytest does not look for, and that says nothing of it. Each one is named: another
    `tests.py` may be a script, which must not run."""
    there = [file for file in files if _is_named(file, _ALONE) and not is_vendored(file)]
    if not there or _names_said(root):
        return []
    ours = [file for file in itertools.islice(there, _MOST_READ) if _HAS_A_TEST.search(text_of(root / file))]
    if not ours:
        return []
    named = [glob.escape(file if "/" in file else f"{root.name}/{file}") for file in ours] if len(ours) <= _MOST_NAMED else _ALONE
    return ["-o", f"python_files={' '.join([*USUAL, *map(shlex.quote, named)])}"]


def django_env(root: pathlib.Path, files: Iterable[str]) -> dict[str, str]:
    """Where Django's settings are, as `manage.py` says, for pytest-django: {} when the project, or the user, tells pytest already."""
    if _DJANGO in os.environ or _said(root, _DJANGO):
        return {}
    ours = [file for file in files if pathlib.PurePosixPath(file).name in ("manage.py", "conftest.py") and not is_vendored(file)][:_MOST_READ]
    if any(_SETS_DJANGO_UP.search(text_of(root / file)) for file in ours if file.endswith("conftest.py")):
        return {}
    named = {django_project.settings_of(text_of(root / file)) for file in ours if file.endswith("manage.py")} - {""}
    return {_DJANGO: named.pop()} if len(named) == 1 else {}


def _names_said(root: pathlib.Path) -> tuple[str, ...]:
    """The names the project gives its files of tests, () when it gives none."""
    given = _said(root, "python_files")
    patterns = given if isinstance(given, list) else str(given).split()
    return tuple(each for each in patterns if isinstance(each, str))


def _said(root: pathlib.Path, key: str) -> object:
    """Pytest runs in the opened folder, with the settings that are there or those of the Python project below."""
    folders = dict.fromkeys((python_folder(root), root))
    return next((said for folder in folders if (said := _said_in_pyproject(folder, key) or _said_in_sections(folder, key))), "")


def _said_in_pyproject(folder: pathlib.Path, key: str) -> object:
    said = pyproject_of(folder).get("tool", {}).get("pytest", {})
    options = (said.get("ini_options") or said) if isinstance(said, dict) else {}
    return options.get(key, "") if isinstance(options, dict) else ""


def _said_in_sections(folder: pathlib.Path, key: str) -> str:
    for name, section in (("pytest.ini", "pytest"), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        settings = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            settings.read_string(text_of(folder / name))
        except configparser.Error:
            continue
        if settings.has_section(section):
            return settings.get(section, key, fallback="")
    return ""
