"""The projects in the manager's list: each was put there by the user, or proposed by the manager and accepted by
the user, since being there lets the manager start and talk to that project's agent."""

from __future__ import annotations

import itertools
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

import pydantic

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

_MAX_BYTES = 256 * 1024
MANAGER = "manager"  # what follows the @ for the manager agent: no project has it


@dataclass(frozen=True)
class Project:
    folder: Path
    agent: str
    name: str  # what follows the @


@dataclass(frozen=True)
class _Kept:
    folder: Path
    agent: str
    name: str = ""  # kept: what the user types with it must not go to another project later


_FILE = pydantic.TypeAdapter(list[_Kept])


class ProjectList:
    def __init__(self, file: Path | None = None):
        self.file = file or user_state() / "manager" / "projects.json"
        self._unread = False  # there is a file, maybe, and it could not be read
        self._kept = self._read()
        self.trouble = f"The list of projects could not be read: {self.file}" if self._unread and self.file.exists() else ""
        self.save: Callable[[list[_Kept]], None] = self.write  # or what hands them to another thread

    def projects(self) -> list[Project]:
        return [Project(kept.folder, kept.agent, kept.name) for kept in self._kept]

    def add(self, folder: Path, agent: str) -> None:
        """At the end; one that is listed gets `agent`."""
        folder = Path(folder).resolve()
        if any(kept.folder == folder for kept in self._kept):
            self._keep([replace(kept, agent=agent) if kept.folder == folder else kept for kept in self._kept])
        else:
            self._keep([*self._kept, _Kept(folder, agent, _free(folder, {MANAGER, *(_same(kept.name) for kept in self._kept)}))])

    def remove(self, folder: Path) -> None:
        self._keep([kept for kept in self._kept if kept.folder != Path(folder).resolve()])

    def _keep(self, kept: list[_Kept]) -> None:
        self._kept = kept
        self.save(kept)

    def write(self, kept: list[_Kept]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        if self._unread and self.file.exists():
            self.file.replace(self.file.with_suffix(".unread.json"))  # the user's list may still be in it
        self._unread = False
        write_atomic(self.file, _FILE.dump_json(kept, indent=1).decode())

    def _read(self) -> list[_Kept]:
        try:
            return _FILE.validate_python(read_json(self.file, _MAX_BYTES))
        except pydantic.ValidationError:
            self._unread = True
            return []


class ManagerChoice:
    """Which agent is the manager; "" until the user said."""

    def __init__(self, file: Path):
        self._file = file
        self.save: Callable[[str], None] = self.write  # or what hands it to another thread
        kept = read_json(file, _MAX_BYTES)
        self.agent = kept["agent"] if isinstance(kept, dict) and isinstance(kept.get("agent"), str) else ""

    def choose(self, agent: str) -> None:
        self.agent = agent
        self.save(agent)

    def write(self, agent: str) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self._file, json.dumps({"agent": agent}))


def _free(folder: Path, taken: set[str]) -> str:
    """The folder's name, with its parent's when another has it, then a number."""
    own = _word(folder.name or "root")
    longer = _word(f"{folder.parent.name}-{own}")
    names = itertools.chain([own, longer], (f"{longer}-{number}" for number in itertools.count(2)))
    return next(name for name in names if _same(name) not in taken)


def _word(text: str) -> str:
    return re.sub(r"\s+", "-", text.strip())


def _same(name: str) -> str:
    """What two names one would call the same have in common; macOS writes é as two characters."""
    return unicodedata.normalize("NFC", name).casefold()


def named(asked: str, names: Iterable[str]) -> str | None:
    """The one of `names` that `asked` means."""
    return next((name for name in names if _same(name) == _same(asked)), None)


def addressed(text: str, names: Iterable[str]) -> tuple[str, str]:
    """Who `@name …` is for, and the rest; ("", text) without a name at the start. ValueError for a
    name nobody has: sent to someone else, it would be worse than not sent."""
    found = re.match(r"\s*@(\S+)\s*(.*)", text, re.DOTALL)
    if found is None:
        return "", text
    asked = found[1].rstrip(",:;")
    name = named(asked, names)
    if name is None:
        raise ValueError(f"No project is called @{asked}")
    return name, found[2]
