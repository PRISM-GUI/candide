"""The files to begin with in a project nobody opened yet: what it says of itself, where its program starts."""

from __future__ import annotations

import os
import pathlib

_MOST = 5
_FEW = 4  # a folder with more code files than that names only where the program starts
_PLACES = ("", "src", "main", "app")  # `main` is ESP-IDF's
_CODE = frozenset(
    ".c .cc .cpp .cxx .f90 .go .ino .ipynb .java .jl .js .kt .py .r .rs .sv .swift .ts .tsx .v .vhd .vhdl .zig".split()
)
_STARTS = ("main", "__main__", "app", "index", "manage", "lib")
_NO_START = ("setup.py", "conftest.py", "noxfile.py")


def first_files(root: pathlib.Path) -> list[str]:
    """At most five, relative to `root`. Only its top folders are read: a project can have thousands."""
    names = _files(root, "")
    readme = sorted(name for name in names if name.lower().partition(".")[0] == "readme")[:1]
    packages = [f"src/{name}" for name in _folders(root / "src")]
    starts, others = [], []
    for place in [*_PLACES, *packages[:_FEW]]:
        code = [path for path in _files(root, place) if _is_code(root, path)]
        found = [path for path in code if _stem(path) in _STARTS]
        starts += sorted(found, key=lambda path: _STARTS.index(_stem(path)))
        others += [path for path in code if path not in found] if len(code) <= _FEW else []
    return [*readme, *starts, *others][:_MOST]


def _files(root: pathlib.Path, place: str) -> list[str]:
    return [f"{place}/{entry.name}" if place else entry.name for entry in _entries(root / place) if _is_file(entry)]


def _folders(folder: pathlib.Path) -> list[str]:
    return [entry.name for entry in _entries(folder) if _is_dir(entry) and not entry.name.startswith((".", "__"))]


def _is_file(entry: os.DirEntry) -> bool:
    try:
        return entry.is_file()
    except OSError:  # gone meanwhile
        return False


def _is_dir(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir()
    except OSError:  # gone meanwhile
        return False


def _entries(folder: pathlib.Path) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as entries:
            return sorted(entries, key=lambda entry: entry.name)
    except OSError:
        return []


def _stem(path: str) -> str:
    return pathlib.PurePosixPath(path).stem.lower()


def _is_code(root: pathlib.Path, path: str) -> bool:
    """Not a tool's settings (`vite.config.ts`), a test (`test_x.py`, `x.test.ts`), nor an empty `__init__.py`."""
    file = pathlib.PurePosixPath(path)
    stem = file.stem.lower()
    if file.suffix.lower() not in _CODE or file.name in _NO_START or "." in stem or stem.startswith("test"):
        return False
    return stem != "__init__" or not _is_empty(root / path)


def _is_empty(file: pathlib.Path) -> bool:
    try:
        return file.stat().st_size == 0
    except OSError:  # gone meanwhile
        return True
