"""How to compile a C or C++ file of a project whose build compiles nothing: a library made of headers, or one that is not set up yet.
clangd by itself looks for no header of the project."""

from __future__ import annotations

import pathlib
from collections.abc import Collection

_CXX = (".cc", ".cpp", ".cxx", ".c++", ".hh", ".hpp", ".hxx")
_HEADERS = "include"  # where the headers of a project, or of a part of it, are by custom
_SAID_THERE = ("compile_flags.txt", "compile_commands.json", "build/compile_commands.json")  # clangd finds these by itself


def guessed(root: pathlib.Path, path: str, files: Collection[str]) -> dict | None:
    """As clangd takes a command; None when there is nothing to tell it. `files`: those of the project."""
    folders = [root / each for each in pathlib.PurePosixPath(path).parents]
    if any((folder / name).is_file() for folder in folders for name in _SAID_THERE):
        return None
    included = [f"-I{folder / _HEADERS}" for folder in folders if (folder / _HEADERS).is_dir()]
    if not included:
        return None
    suffix = pathlib.PurePosixPath(path).suffix
    is_c = suffix == ".c" or suffix == ".h" and not any(each.endswith(_CXX) for each in files)
    header = "-header" if suffix.startswith(".h") else ""
    compiler, language = ("clang", "c") if is_c else ("clang++", "c++")
    return {"workingDirectory": str(root), "compilationCommand": [compiler, *included, "-x", language + header, str(root / path)]}
