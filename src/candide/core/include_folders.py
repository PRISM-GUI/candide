"""The folders a build looks for headers in, from its compile_commands.json."""

from __future__ import annotations

import json
import pathlib
import shlex
from typing import NamedTuple

from candide.core.workspace import BuildFolder


class IncludeFolders(NamedTuple):
    """Folders of the project, relative to it, in the order the compiler looks in them."""

    by_file: dict[str, list[str]]
    all: list[str]  # the first seen first

    def of(self, path: str) -> list[str]:
        """Those of its own command, or all of them for a file no command compiles: a header."""
        return self.by_file.get(path, self.all)


def include_folders(build: BuildFolder | None, root: pathlib.Path) -> IncludeFolders:
    folders = IncludeFolders({}, [])
    if build is None or build.compile_commands is None:
        return folders
    try:
        entries = json.loads(build.compile_commands.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return folders
    for entry in entries:
        try:
            directory = pathlib.Path(entry.get("directory") or root)
            tokens = list(entry["arguments"]) if "arguments" in entry else shlex.split(entry.get("command", ""))
        except (AttributeError, ValueError, TypeError):
            continue  # a broken entry: skip it, keep the rest
        names = [_inside(directory, name, root) for name in _include_flags(tokens)]
        _add(folders.all, names)
        if (file := entry.get("file")) and (key := _inside(directory, file, root)) is not None:
            _add(folders.by_file.setdefault(key, []), names)
    return folders


def _add(folders: list[str], names: list[str | None]) -> None:
    folders += [name for name in dict.fromkeys(names) if name is not None and name not in folders]


def _include_flags(tokens: list[str]) -> list[str]:
    """The -I/-isystem/-iquote dirs of a compile line, joined or separate."""
    names: list[str] = []
    for i, token in enumerate(tokens):
        for prefix in ("-I", "-isystem", "-iquote"):
            if token == prefix and i + 1 < len(tokens):
                names.append(tokens[i + 1])
            elif token.startswith(prefix) and len(token) > len(prefix):
                names.append(token[len(prefix) :])
    return names


def _inside(directory: pathlib.Path, name: str, root: pathlib.Path) -> str | None:
    try:
        return (directory / name).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return None  # outside the project
