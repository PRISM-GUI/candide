"""Where a signal of the waves is in the code: from the test bench, through the modules by their labels, to the module that has it.
The code is read as text."""

from __future__ import annotations

import bisect
import pathlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from candide.plugins.hdl_project import PYTHON, VERILOG, VHDL, is_source, language_of, simulates, without_comments
from candide.plugins.hdl_states import state_names

MOST_PLACES = 50
_LONGEST_NAME = 200
_UNITS = {  # what begins a part of a file, and the module it is of
    VHDL: re.compile(r"^[ \t]*(?:entity\s+(?P<name>\w+)\s+is|(?P<body>architecture)\s+\w+\s+of\s+(?P<of>\w+)\s+is)\b", re.IGNORECASE | re.MULTILINE),
    VERILOG: re.compile(r"^[ \t]*module\s+(?:automatic\s+)?(?P<name>\w+)", re.MULTILINE),
    PYTHON: re.compile(r"^(?:class\s+(?P<name>\w+)|(?=[^\s#)\]}]))", re.MULTILINE),
}
_PACKAGE = re.compile(r"^[ \t]*package\s+(?!body\b)(?:automatic\s+)?(\w+)", re.IGNORECASE | re.MULTILINE)
_USED_PACKAGE = re.compile(r"\b(\w+)::|\buse\s+\w+\.(\w+)", re.IGNORECASE)
_INCLUDED = re.compile(r"`include\s+\"([^\"\n]+)\"")
_SIGNAL_WORDS = r"\b(?:input|output|inout|wire|reg|logic|bit|integer|tri)\b[^;()]*?"


@dataclass(frozen=True)
class Place:
    path: str
    line: int  # from 0
    module: str = field(default="", compare=False)


@dataclass(frozen=True)
class _Unit:
    """An entity, an architecture, a module or a class."""

    module: str
    path: str
    start: int
    end: int
    is_body: bool  # an architecture: its ports are in the entity


def places_of(signal: str, texts: Mapping[str, str]) -> list[Place]:
    """`signal`: its modules and its name, as "counter_tb.dut.count"; `texts`: the sources, by their paths. One place when the
    labels lead to the module; else one in each module that has a signal of that name."""
    return _places_in(signal, *_read(_that_name(signal.split("."), texts)))


def value_names(signals: Iterable[str], texts: Mapping[str, str]) -> dict[str, dict[int, str]]:
    """What the code calls the values of those of the signals whose one place is known, by their paths."""
    signals = list(signals)
    shared = {path: text for path, text in texts.items() if not is_source(path) or "package" in text.lower()}
    code, units = _read(_that_name({word for signal in signals for word in signal.split(".")}, texts) | shared)
    packages = _packages(code, units)
    found = {}
    for signal in signals:
        places = _places_in(signal, code, units)
        if len(places) == 1 and language_of(places[0].path) != PYTHON:
            of = [unit for unit in units if (unit.path, unit.module.lower()) == (places[0].path, places[0].module.lower())]
            found[signal] = state_names("\n".join(code[unit.path][unit.start : unit.end] for unit in of), signal.rpartition(".")[2], _shared_with(places[0].path, code, packages))
    return {signal: names for signal, names in found.items() if names}


def _that_name(words: Iterable[str], texts: Mapping[str, str]) -> dict[str, str]:
    """Each file on the way to a signal says the label or the name that follows. A project may hold a whole suite of tools, and reading the
    code of its thousands of files takes minutes."""
    wanted = [plain.lower() for word in words if (plain := re.match(r"\w*", word)[0])]  # "gen(0)" is written "gen"
    return {path: text for path, text in texts.items() if _has_one(wanted, text.lower())}


def _has_one(words: Iterable[str], text: str) -> bool:
    return any(word in text for word in words)


def _packages(code: Mapping[str, str], units: list[_Unit]) -> dict[str, str]:
    """What each declares, by its name in small letters; "" for a name that two have."""
    found: dict[str, str] = {}
    for path, text in code.items():
        begins = list(_PACKAGE.finditer(text)) if language_of(path) != PYTHON else []
        ends = sorted([*(match.start() for match in begins), *(unit.start for unit in units if unit.path == path), len(text)])
        for match in begins:
            name = match[1].lower()
            found[name] = "" if name in found else text[match.end() : ends[bisect.bisect_right(ends, match.start())]]
    return found


def shared_code(path: str, files: Iterable[str], read_text: Callable[[str], str | None]) -> str:
    """What the packages a file uses and the files it includes from beside it say. `files`: those of the design."""
    included = [str(pathlib.PurePosixPath(path).parent / name) for name in _INCLUDED.findall(read_text(path) or "")]
    texts = {each: text for each in (path, *files, *included) if ".." not in each and (text := read_text(each))}
    if path not in texts:
        return ""
    code, units = _read(texts)
    return _shared_with(path, code, _packages(code, units))


def _shared_with(path: str, code: Mapping[str, str], packages: Mapping[str, str]) -> str:
    """The packages a file uses and the files it includes, whose own includes are not looked at."""
    included = {pathlib.PurePosixPath(name).name for name in _INCLUDED.findall(code[path])}
    texts = [code[path], *(text for other, text in code.items() if other != path and pathlib.PurePosixPath(other).name in included)]
    used = {(verilog or vhdl).lower() for text in texts for verilog, vhdl in _USED_PACKAGE.findall(text)}
    return "\n;".join([*(packages[name] for name in sorted(used & set(packages))), *texts[1:]])


def _read(texts: Mapping[str, str]) -> tuple[dict[str, str], list[_Unit]]:
    code = {path: without_comments(path, text) for path, text in texts.items()}
    return code, [unit for path, text in code.items() for unit in _units_of(path, text)]


def _places_in(signal: str, code: Mapping[str, str], units: list[_Unit]) -> list[Place]:
    *scope, name = signal.split(".")
    module = _module_of(scope, units, code)
    here = [unit for unit in units if _same(unit, module)] if module else []
    return _first_that_name(name, _by_entity(here), code) or _first_that_name(name, _designs_first(units, code), code)


def _units_of(path: str, text: str) -> list[_Unit]:
    if (begins := _UNITS.get(language_of(path))) is None:
        return []
    found = list(begins.finditer(text))
    ends = [match.start() for match in found[1:]] + [len(text)]
    named = [(match.groupdict(), match.start(), end) for match, end in zip(found, ends)]
    return [_Unit(said["name"] or said["of"], path, at, end, bool(said.get("body"))) for said, at, end in named if said["name"] or said.get("of")]


def _same(unit: _Unit, module: str) -> bool:
    return unit.module.lower() == module.lower() if language_of(unit.path) == VHDL else unit.module == module


def _by_entity(units: list[_Unit]) -> list[list[_Unit]]:
    """Where to look first, and then."""
    return [[unit for unit in units if not unit.is_body], [unit for unit in units if unit.is_body]]


def _designs_first(units: list[_Unit], code: Mapping[str, str]) -> list[list[_Unit]]:
    benches = {path for path, text in code.items() if language_of(path) == PYTHON and simulates(text)}
    return [[unit for unit in units if unit.path not in benches], [unit for unit in units if unit.path in benches]]


def _first_that_name(name: str, groups: Iterable[list[_Unit]], code: Mapping[str, str]) -> list[Place]:
    """In the first group where a unit declares it, else in the first where one has the word."""
    groups = list(groups)
    for pattern_of in (_declared, _mentioned):
        for units in groups:
            if found := [place for unit in units if (place := _place_in(unit, code[unit.path], pattern_of(name, language_of(unit.path)))) is not None]:
                return _one_for_a_module(found)[:MOST_PLACES]
    return []


def _one_for_a_module(places: list[Place]) -> list[Place]:
    """An entity and its architecture in one file are one module."""
    return list({(place.path, place.module.lower()): place for place in reversed(places)}.values())[::-1]


def _place_in(unit: _Unit, text: str, pattern: re.Pattern | None) -> Place | None:
    found = pattern.search(text, unit.start, unit.end) if pattern else None
    return Place(unit.path, text.count("\n", 0, found.start("signal")), unit.module) if found else None


def _declared(name: str, language: str) -> re.Pattern:
    named = rf"(?<![\w.])(?P<signal>{re.escape(name)})\b"
    if language == VHDL:
        return re.compile(rf"{named}(?:\s*,\s*\w+)*\s*:(?!=)", re.IGNORECASE)
    if language == VERILOG:
        return re.compile(_SIGNAL_WORDS + named)
    # a name that is set, or the port of an Amaranth component: count: Out(4), "count": Out(4)
    return re.compile(rf"\b(?P<signal>{re.escape(name)})\b(?:\s*=(?!=)|[\"']?\s*:)")


def _mentioned(name: str, language: str) -> re.Pattern | None:
    if language == PYTHON:
        return None
    return re.compile(rf"\b(?P<signal>{re.escape(name)})\b", re.IGNORECASE if language == VHDL else 0)


# From label to label


def _module_of(scope: Iterable[str], units: list[_Unit], code: Mapping[str, str]) -> str:
    """The innermost module that is known, "" for none. A label that is not, as that of a generate block, is passed over; not a
    last one in Python, where only modules have labels."""
    here = followed = ""
    for label in scope:
        inside = [unit for unit in units if _same(unit, here)] if here else []
        followed = _made_in(label, inside, units, code) if here else ""
        followed = followed or next((unit.module for unit in units if _same(unit, label)), "") or ("" if here else _simulated(units, code))
        here = followed or here
    is_python = any(language_of(unit.path) == PYTHON for unit in units if _same(unit, here))
    return followed if is_python else here


def _made_in(label: str, inside: list[_Unit], units: list[_Unit], code: Mapping[str, str]) -> str:
    """The module that has this label where one of these parts uses it."""
    made_of = {VHDL: _made_in_vhdl, VERILOG: _made_in_verilog, PYTHON: lambda label, text: _made_in_python(label, text, _classes(units))}
    return next(filter(None, (made_of[language_of(unit.path)](label, code[unit.path][unit.start : unit.end]) for unit in inside)), "")


def _made_in_vhdl(label: str, text: str) -> str:
    found = re.search(rf"\b{re.escape(label)}\s*:\s*(?:entity\s+|component\s+)?(?:\w+\.)*(\w+)", text, re.IGNORECASE)
    return found[1] if found else ""


def _made_in_verilog(label: str, text: str) -> str:
    used = (_word_before(text[: match.start()].rstrip()) for match in re.finditer(rf"\b{re.escape(label)}\s*\(", text))
    return next(filter(None, used), "")


def _made_in_python(label: str, text: str, classes: set[str]) -> str:
    """The class of "m.submodules.label = Uart(...)", or of "m.submodules.label = self.uart"."""
    word = re.escape(label)
    found = re.search(rf"\bsubmodules(?:\.{word}|\[[\"']{word}[\"']\])\s*=(?!=)([^\n]*)", text)
    return _class_made(found[1], text, classes) if found else ""


def _simulated(units: list[_Unit], code: Mapping[str, str]) -> str:
    """The class the simulations in Python are given, when they are all given the same."""
    classes = _classes(units)
    texts = [text for path, text in code.items() if language_of(path) == PYTHON and simulates(text)]
    given = {_class_made(match[1], text, classes) for text in texts for match in re.finditer(r"\b(?:Simulator|run_simulation)\s*\(([^\n]*)", text)}
    return given.pop() if len(given) == 1 else ""


def _class_made(said: str, text: str, classes: set[str]) -> str:
    """`said`: a call of the class, or first a name that `text` gives to one."""
    if made := _first_class(said, classes):
        return made
    if (name := re.match(r"\s*(?:self\.)?(\w+)", said)) is None:
        return ""
    given = re.finditer(rf"\b{name[1]}\s*=(?!=)([^\n]*)", text)
    return next(filter(None, (_first_class(match[1], classes) for match in given)), "")


def _first_class(said: str, classes: set[str]) -> str:
    return next((called for called in re.findall(r"(\w+)\s*\(", said) if called in classes), "")


def _classes(units: list[_Unit]) -> set[str]:
    return {unit.module for unit in units if language_of(unit.path) == PYTHON}


def _word_before(text: str) -> str:
    """The module in "counter #(.WIDTH(4))", or in "counter"."""
    if text.endswith(")"):
        text = text[: _opening(text)].rstrip()
        if not text.endswith("#"):
            return ""
        text = text[:-1].rstrip()
    found = re.search(r"\w+\Z", text[-_LONGEST_NAME:])
    return found[0] if found else ""


def _opening(text: str) -> int:
    """Where the parenthesis that ends the text opens."""
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += (text[at] == ")") - (text[at] == "(")
        if depth == 0:
            return at
    return 0
