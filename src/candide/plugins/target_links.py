"""Which targets of a build use which. CMake says it; of Meson, only the file it writes for ninja does
(https://ninja-build.org/manual.html#_build_statements)."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.plugins.build_model import Target

_STATEMENT = re.compile(r"^build ((?:[^:$\n]|\$[\s\S])*):((?:[^$\n]|\$[\s\S])*)", re.M)
_PATH = re.compile(r"(?:[^\s$|]|\$[ $:])+")
_ESCAPED = re.compile(r"\$([ $:])")
_OWN_FOLDER = ".p/"  # Meson puts what a target is made of in "its file.p/"


class Links(NamedTuple):
    uses: list[str]
    used_by: list[str]


def links_of(targets: Iterable[Target], name: str, uses: dict[str, set[str]]) -> Links:
    """By name, of the target `name`; `uses`: by id, the ids of what each target needs."""
    names = {target.id: target.name for target in targets}
    asked = {id for id, each in names.items() if each == name}
    if not asked:
        raise ValueError(f"the build has no target named {name!r}")
    needed = {id for each in asked for id in uses.get(each, ())} - asked
    needing = {id for id, others in uses.items() if others & asked} - asked
    return Links(*(sorted({names[id] for id in ids if id in names}, key=str.lower) for ids in (needed, needing)))


def uses_in_ninja(text: str, targets: Iterable[Target], folder: pathlib.Path) -> dict[str, set[str]]:
    """`text`: a build.ninja that Meson wrote in `folder`."""
    owners = {_inside(name, folder): target.id for target in targets for name in target.filenames}

    def owner(path: str) -> str | None:
        return owners.get(path) or owners.get(path.partition(_OWN_FOLDER)[0])

    uses: dict[str, set[str]] = {}
    for statement in _STATEMENT.finditer(text):
        made = {found for path in _paths(statement[1]) if (found := owner(path))}
        needed = {found for path in _paths(statement[2]) if (found := owner(path))} if made else set()
        for target in made:
            uses.setdefault(target, set()).update(needed - {target})
    return uses


def _paths(said: str) -> list[str]:
    return [_ESCAPED.sub(r"\1", path) for path in _PATH.findall(said)]


def _inside(name: str, folder: pathlib.Path) -> str:
    path = pathlib.Path(name)
    return (path.relative_to(folder) if path.is_relative_to(folder) else path).as_posix()
