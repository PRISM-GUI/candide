"""A test bench in Verilog that uses modules in VHDL: Icarus reads no VHDL, so GHDL makes Verilog of each first, with the generics
the bench gives it. Not the other way round: GHDL reads no Verilog."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from candide.core.files import when_not_read
from candide.core.vcd import MADE_UP
from candide.plugins.hdl_libraries import Libraries
from candide.plugins.hdl_mixed import Entity, Step, closing, generic, to_verilog
from candide.plugins.hdl_project import VERILOG, VHDL, ProjectError, in_language, language_of, without_comments

_MODULE = re.compile(r"^[ \t]*module\s+(?:automatic\s+)?(\w+)", re.MULTILINE)
_USED_IN_VHDL = re.compile(r"\bcomponent\s+(\w+)|\bentity\s+work\s*\.\s*(\w+)", re.IGNORECASE)
_INSTANCE = re.compile(r"\s*\w+\s*(?:\[[^\]]*\]\s*)?\(")
_NAMED = re.compile(r"\.\s*(\w+)\s*\((.*)\)", re.DOTALL)
_PLAIN = re.compile(r"-?\d[\d_]{0,30}")
_BASED = re.compile(r"(\d{1,4})?\s*'\s*[sS]?([bBoOdDhH])\s*([\da-fA-F_]{1,300})")
_TEXT = re.compile(r'"([^"\\\n]*)"')
_WIRE_WORD = re.compile(r"\bn\d+\b")
_MADE_UP = re.compile(rb"\s*\$var\s+\w+\s+\d+\s+\S+\s+(n\d+|\\[\w.]+\.\w+)\s")  # a wire, and what goes to a port of an instance
_SCOPE = re.compile(rb"\s*\$scope\s+\w+\s+(\S+)\s+\$end\s*")
_GROUP = MADE_UP.encode()
_LONGEST_HEADER = 64 << 20
_BASES = {"b": 2, "o": 8, "d": 10, "h": 16}
_BITS = 32  # of a plain number
_MOST_BITS = 1200


@dataclass(frozen=True)
class Converted:
    name: str  # as the bench spells it
    entity: str
    generics: tuple[tuple[str, str], ...]  # with their values, as GHDL takes them
    parameters: tuple[str, ...]  # those it is given, and those before them when it is by their places


@dataclass(frozen=True)
class Conversion:
    """The steps that write `made`, the Verilog of all of them: iterate it as they are run."""

    root: pathlib.Path
    folder: str
    vhdl: tuple[str, ...]
    libraries: Libraries
    used: tuple[Converted, ...]
    ghdl: str
    own: frozenset[str]  # the words of the project that look as those GHDL makes up

    @property
    def made(self) -> str:
        return f"{self.folder}/vhdl.v"

    def __iter__(self) -> Iterator[Step]:
        for each in self.used:
            given = [f"-g{name}={value}" for name, value in each.generics]
            yield to_verilog(self.ghdl, each.entity, self.vhdl, self.libraries, self.folder, self._file(each), "-Wno-binding", *given)
        texts = {each: (self.root / self._file(each)).read_text(encoding="utf-8") for each in self.used}
        (self.root / self.made).write_text(_joined(texts), encoding="utf-8")

    def _file(self, used: Converted) -> str:
        return f"{self.folder}/{used.entity}.v"


def used_entities(bench: str, texts: Mapping[str, str], entities: Mapping[str, Entity]) -> list[Converted]:
    """The modules in VHDL that the file `bench` uses, and that the modules in Verilog it uses do."""
    code = {path: without_comments(path, text) for path, text in texts.items() if language_of(path) == VERILOG}
    modules = {match[1]: path for path, text in code.items() for match in _MODULE.finditer(text)}
    named = re.compile(rf"(?<![\w.$`])(?:{'|'.join(map(re.escape, entities))})(?!\w)", re.IGNORECASE) if entities else None
    found: dict[str, Converted] = {}
    for path in _reached(bench, code, modules):
        for match in named.finditer(code[path]) if named else ():
            if match[0] in modules or (given := _given(code[path], match.end())) is None:
                continue
            used = _converted(match[0], entities[match[0].lower()], given, code[path])
            before = found.setdefault(used.entity, used)
            if before.generics != used.generics:
                raise ProjectError(f"{used.name} is given other values in two places: a test bench in Verilog can use a module in VHDL with one only")
    return list(found.values())


def modules_a_vhdl_bench_lacks(bench: str, texts: Mapping[str, str], entities: Mapping[str, Entity]) -> list[str]:
    modules = {match[1].lower(): match[1] for path, text in texts.items() if language_of(path) == VERILOG
               for match in _MODULE.finditer(without_comments(path, text))}
    used = [(match[1] or match[2]).lower() for match in _USED_IN_VHDL.finditer(without_comments(bench, texts[bench]))]
    return [modules[name] for name in dict.fromkeys(used) if name in modules and name not in entities]


def _reached(bench: str, code: Mapping[str, str], modules: Mapping[str, str]) -> list[str]:
    """The files in Verilog that hold what the bench uses, itself first."""
    reached = [bench]
    for path in reached:
        there = {modules[word] for word in set(re.findall(r"\w+", code[path])) & modules.keys()}
        reached += sorted(there - set(reached))
    return reached


def _given(code: str, at: int) -> list[str] | None:
    """What is between the parentheses of "#(…)", none without it; None when no instance follows."""
    given = []
    if opened := re.compile(r"\s*#\s*\(").match(code, at):
        end = closing(code, opened.end())
        given, at = _split(code[opened.end() : end]), end + 1
    return given if _INSTANCE.match(code, at) else None


def _split(text: str) -> list[str]:
    parts, depth, quoted = [""], 0, False
    for letter in text:
        quoted ^= letter == '"'
        depth += 0 if quoted else (letter in "([{") - (letter in ")]}")
        if letter == "," and depth == 0 and not quoted:
            parts.append("")
        else:
            parts[-1] += letter
    return [part.strip() for part in parts if part.strip()]


def _converted(name: str, entity: Entity, given: list[str], code: str) -> Converted:
    generics, spelled = [], []
    for number, part in enumerate(given, 1):
        said, value = named.groups() if (named := _NAMED.fullmatch(part)) else (f"${number}", part)
        generics.append(generic(entity, said, _bits(value.strip(), code, f"{entity.name}: {part}")))
        spelled.append(said if named else entity.generics[number - 1][0])
    return Converted(name, entity.name.lower(), tuple(generics), tuple(spelled))


def _bits(value: str, code: str, what: str, depth: int = 0) -> str:
    """As Yosys writes the value of a parameter: its bits, or a text."""
    if text := _TEXT.fullmatch(value):
        return text[1] if text[1].strip("01xz ") else f"{text[1]} "
    if _PLAIN.fullmatch(value) and -(1 << _BITS - 1) <= (number := int(value.replace("_", ""))) < 1 << _BITS:
        return f"{number % (1 << _BITS):0{_BITS}b}"
    if based := _BASED.fullmatch(value):
        try:
            number = int(based[3].replace("_", ""), _BASES[based[2].lower()])
        except ValueError:
            number = -1
        size = int(based[1] or _BITS)
        if number >= 0 and 0 < size <= _MOST_BITS:
            return f"{number % (1 << size):0{size}b}"
    if re.fullmatch(r"[A-Za-z_]\w*", value) and depth < 10:
        said = re.search(rf"\b(?:parameter|localparam)\b[^;]*?\b{value}\s*=\s*([^,;)]+)", code)
        if said is not None:
            return _bits(said[1].strip(), code, what, depth + 1)
    raise ProjectError(f"{what} is not a number, a text nor a constant that is one: Candide gives a module in VHDL nothing else")


def _joined(texts: Mapping[Converted, str]) -> str:
    """Each module once: what two of them use is in the Verilog of both. Those the bench names come first, with what it
    may give them: GHDL has put the values in already."""
    modules: dict[str, str] = {}
    others = []
    for used, text in texts.items():
        for module in re.split(r"^(?=module\b)", text, flags=re.MULTILINE):
            if (match := _MODULE.match(module)) is None:
                continue
            if match[1].lower() == used.entity:
                parameters = ", ".join(f"parameter {name} = 0" for name in used.parameters)
                modules[used.name] = f"module {used.name}{f' #({parameters})' if parameters else ''}{module[match.end():]}"
            else:
                others.append((match[1], module))
    for name, module in others:
        modules.setdefault(name, module)
    return "".join(modules.values())


def prepared(bench: str, files: list[str], root: pathlib.Path, folder: str, texts: Mapping[str, str],
             entities: Mapping[str, Entity], program: Callable[[str], str], libraries: Libraries = Libraries()) -> Conversion | None:
    """What is to be made before the bench, None when it is all in its language."""
    if language_of(bench) == VHDL:
        if lacks := modules_a_vhdl_bench_lacks(bench, texts, entities):
            raise ProjectError(f"{lacks[0]} is in Verilog, which GHDL does not read: only a test bench in Verilog can use it with modules in VHDL")
        return None
    used = used_entities(bench, texts, entities)
    own = frozenset(match[0] for text in texts.values() for match in _WIRE_WORD.finditer(text))
    return Conversion(root, folder, tuple(in_language(files, VHDL)), libraries, tuple(used), program("ghdl"), own) if used else None


def set_aside(waves: pathlib.Path, own: frozenset[str]) -> None:
    """The waves with the wires GHDL made up in a group after the others: a design has hundreds, which nobody wrote."""
    with waves.open("rb") as file:
        kept, aside, size, scopes = [], {}, 0, []
        while (line := file.readline()) and not line.lstrip().startswith(b"$enddefinitions"):
            size += len(line)
            if size > _LONGEST_HEADER or _GROUP in line:
                return
            if scope := _SCOPE.fullmatch(line):
                scopes.append(scope[1])
            elif line.lstrip().startswith(b"$upscope"):
                del scopes[-1:]
            if (made_up := _MADE_UP.match(line)) and made_up[1].decode() not in own:
                aside.setdefault(tuple(scopes), []).append(line)
            else:
                kept.append(line)
        if not line or not aside:
            return
        with tempfile.NamedTemporaryFile(dir=waves.parent, delete=False) as made:
            made.writelines([*kept, *_grouped(aside), line])
            shutil.copyfileobj(file, made)
    when_not_read(lambda: os.replace(made.name, waves))


def _grouped(aside: Mapping[tuple[bytes, ...], list[bytes]]) -> Iterator[bytes]:
    for scopes, lines in aside.items():
        inside = (_GROUP, *scopes)
        yield from (b"$scope module " + scope + b" $end\n" for scope in inside)
        yield from lines
        yield from [b"$upscope $end\n"] * len(inside)
