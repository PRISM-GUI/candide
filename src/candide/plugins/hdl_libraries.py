"""Which library of VHDL each file is compiled into. The language does not say it in the files, only who uses which: a file is in the
library `maths` when it is in a folder of that name, or when the code names what it declares `maths.something`; or as fpga.toml says."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from candide.core.facts import Fact
from candide.plugins.hdl_project import FILE, VHDL, Project, ReadText, files_of, language_of, without_comments

WORK = "work"  # as each file calls its own library; those of no other are in one of that name
_NOT_OURS = frozenset({WORK, "ieee", "std"})
_LIBRARY = re.compile(r"^[ \t]*library\s+([\w\s,]+);", re.IGNORECASE | re.MULTILINE)
_NAMED = re.compile(r"\b([a-z]\w*)\.([a-z]\w*)", re.IGNORECASE)
_UNIT = re.compile(r"^[ \t]*(?:entity|package(?!\s+body\b))\s+(\w+)\s+is\b", re.IGNORECASE | re.MULTILINE)
# What GHDL and vhdl_ls say of a library that is not in the project (the chip maker's, or one kept elsewhere), and of all that uses it.
_LACKS = re.compile(r"""(?:cannot find resource library "|No such library ')(\w+)""")
_FOLLOWS = re.compile(r"""(?:no declaration for|No declaration of) |unit "\w+" not found in library "(\w+)\"""")


@dataclass(frozen=True)
class Libraries:
    of: Mapping[str, str] = field(default_factory=dict)  # by file, without those of `work`
    units: Mapping[str, str] = field(default_factory=dict)  # by the name of an entity or package in one of these, in lower case

    def imports(self, ghdl: str, how: tuple[str, ...], files: Iterable[str]) -> tuple[tuple[str, ...], ...]:
        """The commands by which GHDL learns the files, before it makes what it is asked for."""
        return tuple((ghdl, "-i", *how, *_as_work(library), *there) for library, there in self._by_library(files))

    def arguments(self, files: Iterable[str], top: str) -> tuple[str, ...]:
        """The files, for `ghdl synth`: it looks for the module `top` in the last library named."""
        there = sorted(self._by_library(files), key=lambda each: each[0] == self.units.get(top.lower(), WORK))
        return tuple(argument for library, paths in there for argument in (*_as_work(library, bool(self.of)), *paths))

    def where(self, folder: str, unit: str) -> tuple[str, ...]:
        """For the commands that make `unit`: where the libraries are, and which has it."""
        return (f"-P{folder}", *_as_work(self.units.get(unit.lower(), WORK))) if self.of else ()

    def _by_library(self, files: Iterable[str]) -> list[tuple[str, list[str]]]:
        found: dict[str, list[str]] = {}
        for path in files:
            found.setdefault(self.of.get(path, WORK), []).append(path)
        return list(found.items())


def _as_work(library: str, always: bool = False) -> tuple[str, ...]:
    return (f"--work={library}",) if always or library != WORK else ()


def libraries_of(root: pathlib.Path, project: Project, files: Iterable[str], read_text: ReadText) -> Libraries:
    ours = [path for path in files if language_of(path) == VHDL]
    texts = {path: read_text(root / path) or "" for path in ours}
    if project.libraries:
        said = {path: library for library, patterns in project.libraries.items() for path in files_of(root, patterns)}
        found = {path: said[path] for path in ours if path in said}
    else:
        found = found_in(texts)
    declared = _declared({path: without_comments(path, texts[path]) for path in found})
    return Libraries(found, {unit: found[path] for unit, path in declared.items()})


def without_consequences(facts: Iterable[Fact]) -> list[Fact]:
    """A library that is not there is said once in each file that asks for it, and no mistake; what follows from it is not said."""
    facts, lacking = list(facts), {}
    names = {said[1].lower() for fact in facts if (said := _LACKS.search(fact.message))}
    for fact in facts:  # GHDL says it of the first file that asks, and of the others what they do not find there
        if (said := _LACKS.search(fact.message) or _FOLLOWS.match(fact.message)) and (said[1] or "").lower() in names:
            lacking.setdefault(fact.location.path, {}).setdefault(said[1].lower(), fact)
    notes = [_note(fact, name) for there in lacking.values() for name, fact in there.items()]
    return notes + [fact for fact in facts if not _follows(fact, lacking.get(fact.location.path, {}))]


def _follows(fact: Fact, lacking: Mapping[str, Fact]) -> bool:
    said = _FOLLOWS.match(fact.message) if lacking else None
    return bool(lacking and _LACKS.search(fact.message)) or bool(said and (said[1] is None or said[1].lower() in lacking))


def _note(fact: Fact, library: str) -> Fact:
    message = f"The library {library} is not in this project: what uses it is not checked. [libraries] in {FILE} says where its files are"
    return replace(fact, message=message, data={**(fact.data or {}), "severity": "note"})


def found_in(texts: Mapping[str, str]) -> dict[str, str]:
    code = {path: without_comments(path, text) for path, text in texts.items()}
    used = {name.strip().lower() for text in code.values() for names in _LIBRARY.findall(text) for name in names.split(",")} - _NOT_OURS
    if not used:
        return {}
    found = {path: library for path in code if (library := _folder_of(path, used))}
    declared = _declared(code)
    named = {path: [(library.lower(), unit.lower()) for library, unit in _NAMED.findall(text)] for path, text in code.items()}
    for pairs in named.values():
        for library, unit in pairs:
            if library in used and unit in declared:
                found.setdefault(declared[unit], library)
    left = list(found)
    while left:  # what a file of a library calls `work` is that library
        path = left.pop()
        for library, unit in named[path]:
            if library == WORK and unit in declared and declared[unit] not in found:
                found[declared[unit]] = found[path]
                left.append(declared[unit])
    return found


def _folder_of(path: str, used: set[str]) -> str:
    """The nearest folder above it that has a library's name."""
    return next((folder.lower() for folder in reversed(path.split("/")[:-1]) if folder.lower() in used), "")


def _declared(code: Mapping[str, str]) -> dict[str, str]:
    """The file of each entity and package, of those that are in one only."""
    files: dict[str, set[str]] = {}
    for path, text in code.items():
        for name in _UNIT.findall(text):
            files.setdefault(name.lower(), set()).add(path)
    return {name: next(iter(there)) for name, there in files.items() if len(there) == 1}
