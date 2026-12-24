"""Whether a project needs other packages than when its environment was made: a note Candide leaves in the
environments it makes. One without a note, made by another program, is never said to be out of date."""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import NamedTuple

from candide.core.files import read_regular
from candide.core.python_env import PythonProject, installed_at, pyproject_of

_NOTE = "candide-needs.json"
_MOST_BYTES = 20_000_000  # a uv.lock is long
_SAID = ("requires-python", "dependencies", "optional-dependencies", "dynamic")


class Installed(NamedTuple):
    needs: str  # what the project asked for then, as `needs_of` says it
    include: tuple[str, ...]  # extras, groups and files installed with it
    itself: bool


def needs_of(root: pathlib.Path, project: PythonProject) -> str:
    """The same as long as the project asks for the same packages, whatever else its files say."""
    said = pyproject_of(root)
    table = said.get("project")
    asked = [{key: table.get(key) for key in _SAID} if isinstance(table, dict) else None, said.get("dependency-groups")]
    digest = hashlib.sha256(json.dumps(asked, sort_keys=True, default=str).encode())
    for path in _files(root, project)[1:]:
        digest.update(path.name.encode() + b"\0" + _read(path) + b"\0")
    return digest.hexdigest()


def write_note(environment: pathlib.Path, installed: Installed) -> None:
    (environment / _NOTE).write_text(json.dumps(installed._asdict()), encoding="utf-8")


def read_note(environment: pathlib.Path) -> Installed | None:
    try:
        said = json.loads(_read(environment / _NOTE))
        return Installed(str(said["needs"]), tuple(map(str, said["include"])), bool(said["itself"]))
    except (ValueError, KeyError, TypeError):
        return None


def is_outdated(root: pathlib.Path, environment: pathlib.Path, project: PythonProject | None) -> bool:
    """The project asks for other packages, and none was installed since, by any program."""
    if project is None or not (environment / _NOTE).is_file():
        return False
    since = installed_at(environment)
    if not any(_written_at(path) > since for path in _files(root, project)):  # looked at every two seconds: cheap first
        return False
    note = read_note(environment)
    return note is not None and note.needs != needs_of(root, project)


def changed_at(root: pathlib.Path, environment: pathlib.Path, project: PythonProject | None) -> float:
    """When the packages, or what the project asks for, last changed."""
    return max([installed_at(environment), *map(_written_at, _files(root, project) if project else ())])


def _files(root: pathlib.Path, project: PythonProject) -> list[pathlib.Path]:
    return [root / name for name in ("pyproject.toml", "setup.py", *(["uv.lock"] if project.by_uv else []), *project.files)]


def _written_at(path: pathlib.Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _read(path: pathlib.Path) -> bytes:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False)
    except (OSError, ValueError):
        return b""
