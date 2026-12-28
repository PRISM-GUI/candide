"""The packages of a project's Python environment: which are there, what asks for them, and the commands that
add, remove and update one. The project's own files name what the user added, when they can."""

from __future__ import annotations

import importlib.metadata
import json
import pathlib
import re
from collections.abc import Iterable
from typing import NamedTuple

from packaging.requirements import Requirement  # copier brings it

from candide.core.files import read_regular, save_text
from candide.core.python_env import PIP, PythonProject, installation, pyproject_of, version_of
from candide.core.python_choice import python_in
from candide.core.python_needs import INSTALLED, Installed, with_included
from candide.core.python_setup import needs_in_setup

PROJECT = "project"  # asked by its own dependencies, not by an extra or a group
_MOST_BYTES = 1_000_000
_NAME = re.compile(r"[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?")
# A name, extras, versions: nothing that is an option of the command, a path or an address. A comma between two
# versions, so that there is one way to read a text and a long one is refused at once.
_VERSION = r"(?:===|[<>=!~]=|[<>])\s*[\w.*+!-]+"
_REQUIREMENT = re.compile(rf"(?P<name>{_NAME.pattern})\s*(?:\[[\w\s,.-]*\])?\s*(?:{_VERSION}(?:\s*,\s*{_VERSION})*)?")
_MOST_LETTERS = 300
# pip and uv take these for a file of the folder they run in, whose code would run.
_ARCHIVES = (".whl", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".tbz", ".xz", ".txz", ".lz", ".tlz", ".lzma", ".zst", ".egg")


class Package(NamedTuple):
    name: str
    version: str = ""  # "" when it is asked for and not installed
    summary: str = ""
    asked: tuple[str, ...] = ()  # PROJECT, an extra, a group or a requirements file
    needed_by: tuple[str, ...] = ()


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def name_in(requirement: str) -> str:
    """The package a requirement names, "" for none: an option, a path, an address."""
    said = requirement.strip()
    found = _NAME.match(said)
    return canonical(found[0]) if found and said[found.end() :][:1] not in ("/", "\\", ":", "+") else ""


def requirement(typed: str) -> str:
    """ValueError for what is no name of a package, with or without versions."""
    asked = typed.strip()
    found = _REQUIREMENT.fullmatch(asked) if len(asked) <= _MOST_LETTERS else None
    if found is None or re.sub(r"\s*\[.*?\]", "", asked).lower().endswith(_ARCHIVES) or found["name"].lower().endswith(_ARCHIVES):
        raise ValueError(f"{typed!r} is not a package: numpy, or numpy>=2")
    return asked


def packages(root: pathlib.Path, environment: pathlib.Path, project: PythonProject | None) -> list[Package]:
    """Those the project asks for first."""
    asked = asked_by(root, project) if project else {}
    found = {canonical(name): each for each in _distributions(environment) if (name := each.metadata.get("Name"))}
    needed: dict[str, list[str]] = {}
    for name, each in found.items():
        for need in each.requires or ():
            if "extra ==" not in need:
                needed.setdefault(name_in(need), []).append(name)
    there = [
        Package(each.metadata["Name"], each.version, each.metadata.get("Summary") or "", asked.get(name, ()), tuple(sorted(needed.get(name, ()))))
        for name, each in found.items()
    ]
    missing = [Package(name, asked=by) for name, by in asked.items() if name not in found]
    return sorted([*there, *missing], key=lambda package: (not package.asked, canonical(package.name)))


def _distributions(environment: pathlib.Path) -> Iterable[importlib.metadata.Distribution]:
    places = packages_of(environment)
    return importlib.metadata.distributions(path=[str(place) for place in places]) if places else ()


def packages_of(environment: pathlib.Path) -> list[pathlib.Path]:
    return [*environment.glob("lib/python*/site-packages"), *environment.glob("Lib/site-packages")]


def has(environment: pathlib.Path, package: str) -> bool:
    return canonical(name_in(package)) in {canonical(name) for each in _distributions(environment) if (name := each.metadata.get("Name"))}


def asked_by(root: pathlib.Path, project: PythonProject) -> dict[str, tuple[str, ...]]:
    """Each package the project's files name, and where."""
    asked: dict[str, dict[str, None]] = {}
    for place, need in needs_named(root, project):
        asked.setdefault(name_in(need), {})[place] = None
    return {name: tuple(where) for name, where in asked.items()}


def lacking(root: pathlib.Path, project: PythonProject, environment: pathlib.Path) -> tuple[str, ...]:
    """What the project itself asks for, extras left out, and this environment does not have. Nothing when that cannot be known."""
    places = packages_of(environment)
    if not places or _sees_another(environment):
        return ()
    said = [need for place, need in needs_named(root, project) if place == PROJECT]
    if not project.declared and "requirements.txt" in project.files:
        said += [line for file in with_included(root, [root / "requirements.txt"], INSTALLED) for line in _read(file).splitlines() if name_in(line)]
    return _not_in(environment, [re.split(r"\s#", need)[0].strip() for need in said])


def lacking_builders(project: PythonProject, environment: pathlib.Path) -> tuple[str, ...]:
    """What Meson or CMake needs to build the project, and this environment does not have."""
    return _not_in(environment, project.builders)


def absent(environment: pathlib.Path, asked: Iterable[str]) -> tuple[str, ...]:
    """Those of `asked` it does not have; none when that cannot be known."""
    return () if _sees_another(environment) or not packages_of(environment) else _not_in(environment, asked)


def _not_in(environment: pathlib.Path, asked: Iterable[str]) -> tuple[str, ...]:
    there = {canonical(name): each.version for each in _distributions(environment) if (name := each.metadata.get("Name"))}
    version = version_of(python) if (python := python_in(environment)) else ""
    return tuple(need for need in dict.fromkeys(asked) if _is_lacking(need, there, version))


def _is_lacking(need: str, there: dict[str, str], python: str) -> bool:
    try:
        asked = Requirement(need)
        of_python = {"python_version": ".".join(python.split(".")[:2]), "python_full_version": python} if python else {}
        if asked.marker is not None and not asked.marker.evaluate(of_python):
            return False
        now = there.get(canonical(asked.name))
        return now is None or not (asked.url or asked.specifier.contains(now, prereleases=True))
    except ValueError:  # written for pip alone, or a version of another time
        return False


def _sees_another(environment: pathlib.Path) -> bool:
    """Whether it has the packages of the Python it was made with too."""
    said = _read(environment / "pyvenv.cfg").lower().replace(" ", "")
    return "include-system-site-packages=true" in said


def wanted_as(root: pathlib.Path, project: PythonProject, name: str) -> list[str]:
    """`name` as the project's files ask for it, with its versions."""
    return list(dict.fromkeys(re.split(r"\s#", need)[0].strip() for _place, need in needs_named(root, project) if name_in(need) == canonical(name)))


def needs_named(root: pathlib.Path, project: PythonProject) -> list[tuple[str, str]]:
    """Each line that names a package, after what asks for it: PROJECT, an extra, a group, a requirements file. A setup.py is read too, never run."""
    said = pyproject_of(root)
    table = said.get("project")
    table = table if isinstance(table, dict) else {}
    places = [
        *([(PROJECT, table.get("dependencies"))] if project.declared else [(place or PROJECT, needs) for place, needs in needs_in_setup(root)]),
        *_items(table.get("optional-dependencies")),
        *_items(said.get("dependency-groups")),
        *((name, _read(root / name).splitlines()) for name in project.files),
    ]
    return [
        (place, need)
        for place, needs in places if isinstance(needs, list)
        for need in needs if isinstance(need, str) and name_in(need)
    ]


def _items(table: object) -> list[tuple[str, object]]:
    return list(table.items()) if isinstance(table, dict) else []


def adding(
    project: PythonProject | None, python: pathlib.Path, wanted: str, place: str, *, uv: str | None
) -> list[list[str]]:
    """The commands that install `wanted` and write it in the project's pyproject.toml; a requirements file is
    `noted`'s, and a file that Poetry writes is left to `poetry add`. `place`: PROJECT, an extra or a group (a new name makes a group)."""
    indexes = project.indexes if project is not None else ()
    installed = installation(python, wanted, uv=uv, indexes=indexes)
    if project is None or not project.declared or project.by_poetry or uv is None or place in project.files:
        return [installed]
    if project.by_uv:
        return [[uv, "add", *_place(project, place), wanted]]
    return [installed, [uv, "add", "--frozen", *_place(project, place), wanted]]


def removing(
    project: PythonProject | None, python: pathlib.Path, name: str, asked: tuple[str, ...], *, uv: str | None,
    kept: Installed | None = None,
) -> list[list[str]]:
    """`kept`: what the environment was made with. `uv remove` alone would take the extras out too, and a file that
    Poetry writes is left to `poetry remove`."""
    asked = tuple(place for place in asked if project is None or place not in project.files)
    gone = [uv, "pip", "uninstall", "--python", str(python), name] if uv else [str(python), *PIP, "uninstall", "-y", name]
    if project is None or not project.declared or project.by_poetry or uv is None:
        return [gone]
    if project.by_uv and asked:
        after = gone if kept is None else [uv, "sync", *_kept(project, kept)]
        return [*([uv, "remove", "--no-sync", *_place(project, place), name] for place in asked), after]
    return [gone, *([uv, "remove", "--frozen", *_place(project, place), name] for place in asked)]


def _kept(project: PythonProject, kept: Installed) -> list[str]:
    choices = [part for name in kept.include if name in project.choices for part in ("--extra" if name in project.extras else "--group", name)]
    return [*choices, *([] if kept.itself else ["--no-install-project"])]


def updating(project: PythonProject | None, python: pathlib.Path, name: str, wanted: list[str], *, uv: str | None) -> list[list[str]]:
    """`wanted`: the package as the project asks for it, empty when it does not."""
    indexes = project.indexes if project is not None else ()
    if uv is None:
        return [[str(python), *PIP, "install", "--upgrade", *indexes, *(wanted or [name])]]
    if project is not None and project.by_uv:
        return [[uv, "lock", "--upgrade-package", name], [uv, "sync", "--inexact"]]
    return [[uv, "pip", "install", "--python", str(python), *indexes, "--upgrade-package", name, *(wanted or [name])]]


def _place(project: PythonProject, place: str) -> list[str]:
    if place in ("", PROJECT):
        return []
    if not _NAME.fullmatch(place):
        raise ValueError(f"{place!r} is not the name of a group")
    return ["--optional" if place in project.extras else "--group", place]


def outdated_command(python: pathlib.Path, *, uv: str | None) -> list[str]:
    asked = ["list", "--outdated", "--format", "json"]
    return [uv, "pip", *asked, "--python", str(python)] if uv else [str(python), *PIP, *asked, "--disable-pip-version-check"]


def newest_in(answer: str) -> dict[str, str]:
    """The newest version of each package that has a newer one, from what `outdated_command` prints."""
    return {canonical(each["name"]): str(each["latest_version"]) for each in json.loads(answer)}


def note_requirement(file: pathlib.Path, wanted: str) -> None:
    """Writes `wanted` in a requirements file, in place of the line that named the package."""
    lines, name = _lines_to_change(file), name_in(wanted)
    at = next((index for index, line in enumerate(lines) if name_in(line) == name), len(lines))
    _write(file, [*lines[:at], wanted, *lines[at + 1 :]])


def forget_requirement(file: pathlib.Path, name: str) -> None:
    _write(file, [line for line in _lines_to_change(file) if name_in(line) != canonical(name)])


def _lines_to_change(file: pathlib.Path) -> list[str]:
    try:
        text = read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"{file.name} was not changed: {error}") from error
    lines = text.splitlines()
    if any(line.endswith("\\") for line in lines):
        raise ValueError(f"{file.name} was not changed: another program writes it, with the packages' hashes")
    return lines


def _write(file: pathlib.Path, lines: list[str]) -> None:
    try:
        save_text(file, "".join(f"{line}\n" for line in lines))
    except OSError as error:
        raise ValueError(f"{file.name} was not changed: {error}") from error


def _read(path: pathlib.Path) -> str:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, ValueError):
        return ""
