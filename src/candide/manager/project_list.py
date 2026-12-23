"""The projects the user put in the manager's list: only the user adds one, since being there lets
the manager start and talk to that project's agent."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pydantic

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

_MAX_BYTES = 256 * 1024


@dataclass(frozen=True)
class Project:
    folder: Path
    agent: str
    name: str  # what follows the @


@dataclass(frozen=True)
class _Kept:
    folder: Path
    agent: str


_FILE = pydantic.TypeAdapter(list[_Kept])


class ProjectList:
    def __init__(self, file: Path | None = None):
        self.file = file or user_state() / "manager" / "projects.json"
        self._kept = self._read()

    def projects(self) -> list[Project]:
        names = _names([kept.folder for kept in self._kept])
        return [Project(kept.folder, kept.agent, name) for kept, name in zip(self._kept, names, strict=True)]

    def add(self, folder: Path, agent: str) -> None:
        """At the end; one that is listed gets `agent`."""
        new = _Kept(Path(folder).resolve(), agent)
        if any(kept.folder == new.folder for kept in self._kept):
            self._write([new if kept.folder == new.folder else kept for kept in self._kept])
        else:
            self._write([*self._kept, new])

    def remove(self, folder: Path) -> None:
        self._write([kept for kept in self._kept if kept.folder != Path(folder).resolve()])

    def _write(self, kept: list[_Kept]) -> None:
        self._kept = kept
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, _FILE.dump_json(kept, indent=1).decode())

    def _read(self) -> list[_Kept]:
        try:
            return _FILE.validate_python(read_json(self.file, _MAX_BYTES) or [])
        except pydantic.ValidationError:
            return []


def _names(folders: Sequence[Path]) -> list[str]:
    """The folder's name, with its parent's when another has the same, then a number."""
    own = [_word(folder.name or "root") for folder in folders]
    count = Counter(name.casefold() for name in own)
    taken = {name for name in count if count[name] == 1}
    names = []
    for folder, name in zip(folders, own, strict=True):
        if count[name.casefold()] > 1:
            name = _free(_word(f"{folder.parent.name}-{name}"), taken)
            taken.add(name.casefold())
        names.append(name)
    return names


def _free(name: str, taken: set[str]) -> str:
    free, number = name, 2
    while free.casefold() in taken:
        free, number = f"{name}-{number}", number + 1
    return free


def _word(text: str) -> str:
    return re.sub(r"\s+", "-", text.strip())


def addressed(text: str, names: Iterable[str]) -> tuple[str, str]:
    """Who `@name …` is for, and the rest; ("", text) without a name at the start. ValueError for a
    name nobody has: sent to someone else, it would be worse than not sent."""
    found = re.match(r"\s*@(\S+)\s*(.*)", text, re.DOTALL)
    if found is None:
        return "", text
    asked = found[1].rstrip(",:;")
    name = next((name for name in names if name.casefold() == asked.casefold()), None)
    if name is None:
        raise ValueError(f"No project is called @{asked}")
    return name, found[2]
