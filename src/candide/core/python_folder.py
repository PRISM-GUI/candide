"""Where the Python project is: in the folder that is opened, or in one below it, as the bindings of a C++ or Rust library are."""

from __future__ import annotations

import itertools
import os
import pathlib
from collections.abc import Iterator

from candide.core.python_env import read_project

_DEPTH = 2  # crates/demo-py
_MOST_FOLDERS = 300  # looked at in each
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
