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
from typing import NamedTuple

from candide.core.files import read_json, write_atomic

_MOST = 200
_EARLIER = 10  # for one program
_PLACE = re.compile(r"\{(file|project)\}")
_MOST_BYTES = 1 << 20
_NAME = re.compile(r"[^=\0]+")
_TARGET = "target:"


class OptionsError(ValueError):
    """The message says what is wrong in what was typed."""


def of_target(name: str) -> str:
    """The program a target of the build is."""
    return _TARGET + name


def name_of_target(program: str) -> str | None:
    """None for a file."""
    return program.removeprefix(_TARGET) if program.startswith(_TARGET) else None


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


class Wanted(NamedTuple):
    words: list[str]
    environment: dict[str, str]
    folder: pathlib.Path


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

    def wanted(self, root: pathlib.Path, own: pathlib.Path, shown: str | None) -> Wanted:
        """For one run: `{file}` stands for `shown`, the file the user looks at, and `{project}` for `root`, in full."""
        places = {"project": str(root), "file": None if shown is None else str(root / shown)}
        folder = RunOptions(folder=_placed(self.folder, places)).cwd(root, own)
        given = {name: _placed(value, places) for name, value in self.environment().items()}
        return Wanted([_placed(word, places) for word in self.words()], given, folder)


def _placed(word: str, places: Mapping[str, str | None]) -> str:
    """After the words were separated: a path with a space stays one word."""

    def place(found: re.Match) -> str:
        if (path := places[found[1]]) is None:
            raise OptionsError(f"Open a file: {found[0]} stands for the shown one")
        return path

    return _PLACE.sub(place, word)


class _Entry(NamedTuple):
    now: RunOptions
    before: tuple[RunOptions, ...] = ()  # the latest first


class KeptRunOptions:
    """In `file`, or while Candide runs only."""

    def __init__(self, file: pathlib.Path | None = None):
        self._file = file
        stored = read_json(file, _MOST_BYTES, allow_symlink=False) if file is not None else None
        entries = stored.items() if isinstance(stored, dict) else ()
        self._kept = {name: _read_entry(entry) for name, entry in entries if isinstance(entry, dict)}

    def of(self, program: str) -> RunOptions:
        return self._entry(program).now

    def before(self, program: str) -> tuple[RunOptions, ...]:
        """What it ran with earlier, the latest first."""
        return self._entry(program).before

    def _entry(self, program: str) -> _Entry:
        return self._kept.get(program, _Entry(RunOptions()))

    def keep(self, program: str, options: RunOptions) -> None:
        now, before = self._entry(program)
        earlier = tuple(each for each in dict.fromkeys((now, *before)) if each not in (options, RunOptions()))[:_EARLIER]
        others = {name: kept for name, kept in self._kept.items() if name != program}
        self._write(others if options == RunOptions() and not earlier else {**others, program: _Entry(options, earlier)})

    def programs(self) -> list[str]:
        return list(self._kept)

    def move(self, old: str, new: str) -> None:
        if old in self._kept:
            self._write({new if name == old else name: kept for name, kept in self._kept.items() if name != new})

    def _write(self, kept: Mapping[str, _Entry]) -> None:
        self._kept = dict(list(kept.items())[-_MOST:])
        if self._file is not None:
            write_atomic(self._file, json.dumps({name: _written(entry) for name, entry in self._kept.items()}, indent=1))


def _written(entry: _Entry) -> dict:
    return {**asdict(entry.now), **({"before": [asdict(each) for each in entry.before]} if entry.before else {})}


def _read_entry(entry: dict) -> _Entry:
    before = entry.get("before")
    return _Entry(_read(entry), tuple(_read(each) for each in before[:_EARLIER] if isinstance(each, dict)) if isinstance(before, list) else ())


def _read(entry: dict) -> RunOptions:
    known = {field.name: entry[field.name] for field in fields(RunOptions) if type(entry.get(field.name)) is type(field.default)}
    return RunOptions(**known)
