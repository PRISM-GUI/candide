"""Where the Python project is: in the folder that is opened, or in one below it, as the bindings of a C++ or Rust library are."""

from __future__ import annotations

import itertools
import os
import pathlib
from collections.abc import Iterator

from candide.core.python_env import PythonProject, read_project
from candide.core.python_workspace import is_plain

_DEPTH = 2  # crates/demo-py
_MOST_FOLDERS = 300  # looked at in each
_MOST_PACKAGES = 60
_LEFT_OUT = {
    "build", "docs", "doc", "examples", "example", "tests", "test", "templates", "benchmarks", "node_modules", "target",
    "subprojects", "third_party", "third-party", "thirdparty", "3rdparty", "vendor", "vendored", "extern", "externals",
}


def python_folder(root: pathlib.Path) -> pathlib.Path:
    """`root` too when there is no Python project, or when several below it leave a doubt."""
    if read_project(root) is not None:
        return root
    found = list(itertools.islice(_projects_below(root, _DEPTH), 2))
    return found[0] if len(found) == 1 else root


def packages_side_by_side(root: pathlib.Path) -> PythonProject | None:
    """The project that several Python packages make in a folder that says nothing itself; None when there are not several."""
    if read_project(root) is not None:
        return None
    found = [folder.relative_to(root).as_posix() for folder in itertools.islice(_projects_below(root, _DEPTH), _MOST_PACKAGES) if (read_project(folder) or PythonProject()).package]
    parts = tuple(filter(is_plain, found))
    return PythonProject(parts=parts) if len(parts) > 1 else None


def _projects_below(folder: pathlib.Path, depth: int) -> Iterator[pathlib.Path]:
    for below in _folders(folder):
        project = read_project(below) if (below / "pyproject.toml").is_file() else None
        if project is not None and project.declared:
            yield below
        elif depth > 1:
            yield from _projects_below(below, depth - 1)


def _folders(folder: pathlib.Path) -> list[pathlib.Path]:
    try:
        with os.scandir(folder) as entries:
            there = [entry.name for entry in itertools.islice(entries, _MOST_FOLDERS) if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    return [folder / name for name in sorted(there) if not name.startswith(".") and name.lower() not in _LEFT_OUT]
