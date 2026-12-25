"""How the user wants a program of the project to run: its arguments, its variables, its folder; kept for each program, a
file or a target, and used by whatever runs, debugs or profiles it."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields

from candide.core.files import read_json, write_atomic

_MOST = 200
_MOST_BYTES = 1 << 20
_NAME = re.compile(r"[^=\0]+")
_TARGET = "target:"


class OptionsError(ValueError):
    """The message says what is wrong in what was typed."""


def of_target(name: str) -> str:
    """The program a target of the build is."""
    return _TARGET + name


def words(text: str) -> list[str]:
    """As a shell separates them, quotes and all; nothing else of a shell: `*`, `$` and `~` stay as they are."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=False)
    lexer.whitespace_split, lexer.commenters = True, ""
    if os.name == "nt":
        lexer.escape = ""  # C:\\data
    try:
        return list(lexer)
    except ValueError:
        raise OptionsError("A quote is not closed") from None


@dataclass(frozen=True)
class RunOptions:
    arguments: str = ""  # as typed
    variables: str = ""  # NAME=value, separated as the arguments are
    folder: str = ""  # from the project's; "": the program's own
    terminal: bool = False  # in the Terminal panel, where it can be answered

    def words(self) -> list[str]:
        return words(self.arguments)

    def environment(self) -> dict[str, str]:
        found = [word.partition("=") for word in words(self.variables)]
        for name, equals, _value in found:
            if not equals or not _NAME.fullmatch(name):
                raise OptionsError(f"A variable is written NAME=value: {name}{equals}")
        return {name: value for name, _equals, value in found}

    def cwd(self, root: pathlib.Path, own: pathlib.Path) -> pathlib.Path:
        folder = root / pathlib.Path(self.folder.strip()).expanduser() if self.folder.strip() else own
        if not folder.is_dir():
            raise OptionsError(f"There is no folder {self.folder.strip() or own}")
        return folder


class KeptRunOptions:
    """In `file`, or while Candide runs only."""

    def __init__(self, file: pathlib.Path | None = None):
        self._file = file
        stored = read_json(file, _MOST_BYTES, allow_symlink=False) if file is not None else None
        self._kept = {name: _read(entry) for name, entry in stored.items() if isinstance(entry, dict)} if isinstance(stored, dict) else {}

    def of(self, program: str) -> RunOptions:
        return self._kept.get(program, RunOptions())

    def keep(self, program: str, options: RunOptions) -> None:
        others = {name: kept for name, kept in self._kept.items() if name != program}
        self._write(others if options == RunOptions() else {**others, program: options})

    def programs(self) -> list[str]:
        return list(self._kept)

    def move(self, old: str, new: str) -> None:
        if old in self._kept:
            self._write({new if name == old else name: kept for name, kept in self._kept.items() if name != new})

    def _write(self, kept: Mapping[str, RunOptions]) -> None:
        self._kept = dict(list(kept.items())[-_MOST:])
        if self._file is not None:
            write_atomic(self._file, json.dumps({name: asdict(options) for name, options in self._kept.items()}, indent=1))


def _read(entry: dict) -> RunOptions:
    known = {field.name: entry[field.name] for field in fields(RunOptions) if type(entry.get(field.name)) is type(field.default)}
    return RunOptions(**known)
