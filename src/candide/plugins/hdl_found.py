"""What a folder of VHDL or Verilog files has without a fpga.toml: its test benches, its top module, and the files each of them needs."""

from __future__ import annotations

import glob
import pathlib
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass

from candide.plugins.hdl_cocotb import driven, first_test
from candide.plugins.hdl_libraries import found_in as libraries
from candide.plugins.hdl_prove import claimers
from candide.plugins.hdl_project import FILE, PYTHON, VHDL, Project, ReadText, is_source, language_of, without_comments

MOST_FOUND = 2_000  # files; a larger project says what is what in a fpga.toml
_VHDL_UNIT = re.compile(
    r"^[ \t]*(?:(?P<entity>entity)\s+(?P<name>\w+)\s+is\b|architecture\s+\w+\s+of\s+(?P<of>\w+)\s+is\b|(?P<package>package)\s+(?!body\b)(?P<package_name>\w+)\s+is\b"
    r"|package\s+body\s+(?P<body>\w+)\s+is\b)",
    re.IGNORECASE | re.MULTILINE,
)
_VERILOG_UNIT = re.compile(
    r"^[ \t]*(?:module\s+(?:automatic\s+)?(?P<name>\w+)|(?P<package>package)\s+(?P<package_name>\w+)\s*;|interface\s+(?P<interface>\w+)\s*(?:[;(#]|import\b))", re.MULTILINE
)
_VERILOG_PORTS = re.compile(r"\s*(?:import\b[^;]*;\s*)*(?:#\s*\((?:[^()]|\([^()]*\))*\)\s*)?\(\s*[^\s)]")
_VHDL_PORTS = re.compile(r"\bport\s*\(", re.IGNORECASE)
_VHDL_USES = re.compile(r"^[ \t]*use\s+\w+\.(\w+)", re.IGNORECASE | re.MULTILINE)  # before the unit that it is for
_VHDL_COMPONENT = re.compile(r"\bcomponent\s+\w+", re.IGNORECASE)  # said in a package for all who want it: that needs none of them
_WORD = re.compile(r"\w+")


@dataclass
class _Unit:
    """A module, an entity with its architectures, or a package, in one file."""

    name: str
    path: str
    package: bool = False
    ports: bool = False
    words: frozenset[str] = frozenset()

    @property
    def is_bench(self) -> bool:
        return not self.package and not self.ports


def has_hardware(root: pathlib.Path, files: Iterable[str], read_text: ReadText) -> bool:
    """Whether some file describes hardware: others than Verilog's end in .v too."""
    ours = _hardware_files(files)
    return len(ours) <= MOST_FOUND and any(_units_in(path, read_text(root / path) or "") for path in ours)


def _hardware_files(files: Iterable[str]) -> list[str]:
    return [path for path in files if is_source(path) and language_of(path) != PYTHON]


def found_in(root: pathlib.Path, files: Iterable[str], read_text: ReadText, top: str = "") -> Project:
    """`top`: the module the project says it is."""
    units = [unit for path in sorted(_hardware_files(files))[:MOST_FOUND] for unit in _units_in(path, read_text(root / path) or "")]
    benches = [unit for unit in units if unit.is_bench]
    proved = [unit for unit in units if not unit.is_bench and not unit.package and unit.name in claimers(unit.path, read_text(root / unit.path) or "")]
    named = [unit for unit in units if not unit.is_bench and top and unit.name.lower() == top.lower()]
    driving = _with_cocotb(root, files, read_text, [unit for unit in units if unit.ports and not unit.package], top)
    first, why = (named[0], "") if named else _top([unit for unit in units if not unit.is_bench], _in_libraries(root, units, read_text))
    return Project(
        top=top or (first.name if first else ""),
        sources=_escaped(_needed(first, units) if first else _in_order({unit.path for unit in units if not unit.is_bench}, units)),
        tests=_escaped(sorted({unit.path for unit in benches} | driving.keys())),
        no_top=why,
        needs={path: _escaped(_needed_by_file(path, benches + proved, units)) for path in {unit.path for unit in benches + proved}}
        | {path: _escaped(_needed(unit, units)) for path, unit in driving.items() if unit},
    )


def _with_cocotb(root: pathlib.Path, files: Iterable[str], read_text: ReadText, designs: list[_Unit], top: str) -> dict[str, _Unit | None]:
    """The files of tests in Python, and what each drives."""
    first = _top(designs, _in_libraries(root, designs, read_text))[0]
    found = {}
    for path in sorted(path for path in files if is_source(path) and language_of(path) == PYTHON):
        if first_test(read_text(root / path) or "") is not None:
            name = driven(path, [unit.name for unit in designs], top or (first.name if first else ""), lambda each: read_text(root / each))
            found[path] = _nearest([unit for unit in designs if unit.name == name], path) if name else None
    return found


def _escaped(paths: Iterable[str]) -> tuple[str, ...]:
    return tuple(map(glob.escape, paths))


def _units_in(path: str, text: str) -> list[_Unit]:
    code, vhdl = without_comments(path, text), language_of(path) == VHDL
    found = list((_VHDL_UNIT if vhdl else _VERILOG_UNIT).finditer(code))
    ends = [match.start() for match in found[1:]] + [len(code)]
    used = {name.lower() for name in _VHDL_USES.findall(code)} if vhdl else set()
    units: dict[str, _Unit] = {}
    for match, end in zip(found, ends):
        said = match.groupdict()
        name = next(said[group] for group in ("name", "of", "package_name", "body", "interface") if said.get(group))
        key, body = name.lower() if vhdl else name, code[match.end() : end]
        unit = units.setdefault(key, _Unit(name, path))
        unit.package |= bool(said["package"] or said.get("body") or said.get("interface"))
        # An architecture whose entity is in another file is no test bench of its own.
        unit.ports |= bool(said.get("of") and not any(each["entity"] and each["name"].lower() == key for each in found))
        unit.ports |= bool(_VHDL_PORTS.search(body) if vhdl and said["entity"] else not vhdl and _VERILOG_PORTS.match(body))
        if vhdl and unit.package:
            body = _VHDL_COMPONENT.sub("", body)
        unit.words = (unit.words | used).union(_WORD.findall(body.lower() if vhdl else body)) - {key}
    return list(units.values())


def _key(unit: _Unit) -> str:
    return unit.name.lower() if language_of(unit.path) == VHDL else unit.name


def _in_libraries(root: pathlib.Path, units: Iterable[_Unit], read_text: ReadText) -> set[str]:
    return set(libraries({path: read_text(root / path) or "" for path in {unit.path for unit in units} if language_of(path) == VHDL}))


def _top(designs: list[_Unit], in_libraries: set[str]) -> tuple[_Unit | None, str]:
    """The module that no other uses, and why there is none. A library's is there for whoever wants it."""
    used = {word for unit in designs for word in unit.words}
    tops = [unit for unit in designs if not unit.package and _key(unit) not in used]
    tops = [unit for unit in tops if unit.path not in in_libraries] or tops
    if len(tops) > 1 and len(named := [unit for unit in tops if _key(unit).lower() == "top"]) == 1:
        tops = named
    if len(tops) == 1:
        return tops[0], ""
    how = f'a file {FILE} with top = "..." says which'
    if not tops:
        return None, f"no top module was found: {how}"
    shown = " or ".join(f"{unit.name} ({unit.path})" for unit in tops[:5])
    return None, f"{shown}{' or others' if len(tops) > 5 else ''}: any may be the top module, {how}"


def _needed_by_file(path: str, benches: list[_Unit], units: list[_Unit]) -> tuple[str, ...]:
    paths = {needed for bench in benches if bench.path == path for needed in _needed(bench, units)}
    return tuple(_in_order(paths, units))


def _needed(unit: _Unit, units: list[_Unit]) -> list[str]:
    """The files that hold it and all it uses, however deep; of two modules with the same name, the nearest."""
    by_name: dict[str, list[_Unit]] = {}
    for each in units:
        by_name.setdefault(_key(each), []).append(each)
    reached, left = {id(unit): unit}, [unit]
    while left:
        user = left.pop()
        beside = [each for each in units if each.path == user.path and not each.is_bench]  # compiled with it, so what they use is needed
        for each in [*(_nearest(by_name[word], user.path) for word in user.words & by_name.keys()), *beside]:
            if id(each) not in reached:
                reached[id(each)] = each
                left.append(each)
    return _in_order({each.path for each in reached.values()}, units)


def _nearest(there: list[_Unit], path: str) -> _Unit:
    folder = posixpath.dirname(path) or "."
    return min(there, key=lambda unit: (posixpath.relpath(posixpath.dirname(unit.path) or ".", folder).count("/"), unit.path != path, posixpath.dirname(unit.path) != folder))


def _in_order(paths: set[str], units: Iterable[_Unit]) -> list[str]:
    """Packages first: Verilog reads them before what uses them."""
    packages = {unit.path for unit in units if unit.package}
    return sorted(paths, key=lambda path: (path not in packages, path))
