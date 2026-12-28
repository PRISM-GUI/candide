"""Misspelt words, as `typos` finds them (https://github.com/crate-ci/typos): it knows the usual mistakes instead of all the words
there are, so names and other languages are left alone. What it reads from the project (`typos.toml`) only says which words
are right."""

from __future__ import annotations

import json
import pathlib
import subprocess
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from candide.core import programs, tools
from candide.core.files import read_regular, write_atomic

NAME = "typos"
_ASKED = ("--format", "json", "--no-check-filenames")
_SECONDS = 60
_MOST_BYTES = 1 << 20
_MOST = 5000  # in a project


class Misspelt(NamedTuple):
    line: int  # from 0
    begin: int  # bytes in the line
    end: int
    word: str
    instead: tuple[str, ...]  # the likeliest first; none for a word a project forbids


class NoProgram(Exception):
    pass


def program(root: pathlib.Path) -> str | None:
    """Candide's own, else the user's; never one that the project brought."""
    return str(tools.executable(NAME)) if tools.has(NAME) else programs.find(NAME, outside=[root])


def in_text(found: str, root: pathlib.Path, text: str) -> list[Misspelt]:
    return next(iter(_asked(found, root, "-", text).values()), [])


def in_project(found: str, root: pathlib.Path) -> dict[str, list[Misspelt]]:
    """By path, but for the files git ignores."""
    return dict(sorted((pathlib.PurePath(path).as_posix(), words) for path, words in _asked(found, root, ".").items()))


def read(output: str) -> dict[str, list[Misspelt]]:
    found: dict[str, list[Misspelt]] = {}
    for row in output.splitlines()[:_MOST]:
        said = json.loads(row)
        if said.get("type") == "typo" and "line_num" in said:
            begin, word = said["byte_offset"], said["typo"]
            found.setdefault(said["path"], []).append(
                Misspelt(said["line_num"] - 1, begin, begin + len(word.encode()), word, tuple(said["corrections"]))
            )
    return found


def _asked(found: str, root: pathlib.Path, what: str, text: str | None = None) -> dict[str, list[Misspelt]]:
    given = {"input": text.encode()} if text is not None else {"stdin": subprocess.DEVNULL}
    done = subprocess.run([found, *_ASKED, what], cwd=root, capture_output=True, timeout=_SECONDS, **given)
    if done.returncode not in (0, 2):  # 2: there are some
        raise ValueError((done.stderr.decode(errors="replace").strip().splitlines() or [f"{NAME} failed"])[-1])
    return read(done.stdout.decode(errors="replace"))


def moved(found: Iterable[Misspelt], old: Sequence[str], new: Sequence[str]) -> list[Misspelt]:
    """In the lines `new`, what was found in `old`; what is in a line changed since is left out."""
    same = _first_other(old, new)
    after = min(_first_other(old[::-1], new[::-1]), min(len(old), len(new)) - same)
    down = len(new) - len(old)
    kept = (each if each.line < same else each._replace(line=each.line + down) if each.line >= len(old) - after else None for each in found)
    return [each for each in kept if each is not None]


def _first_other(one: Sequence[str], other: Sequence[str]) -> int:
    return next((at for at, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))


class RightWords:
    """The words the user says are right in this project, whatever their capitals: a line each in `file`."""

    def __init__(self, file: pathlib.Path | None):
        self._file = file
        self._words = self._read()

    def among(self, found: Iterable[Misspelt]) -> list[Misspelt]:
        """Those of `found` that are not right."""
        return [each for each in found if each.word.lower() not in self._words]

    def accept(self, word: str) -> None:
        words = self._read() | self._words | {word.lower()}
        if self._file is not None:
            write_atomic(self._file, "".join(f"{each}\n" for each in sorted(words)))
        self._words = words

    def _read(self) -> frozenset[str]:
        if self._file is None:
            return frozenset()
        try:
            text = read_regular(self._file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
        except OSError:
            return frozenset()
        return frozenset(line.strip().lower() for line in text.splitlines() if line.strip())
