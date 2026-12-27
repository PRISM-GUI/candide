"""A design in both VHDL and Verilog as one netlist. Yosys reads the Verilog and says which modules are missing; GHDL makes Verilog
of each that is an entity, with the generics it is given there; and again, as what GHDL made may use Verilog in its turn."""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from candide.plugins.hdl_libraries import Libraries
from candide.plugins.hdl_project import VHDL, VHDL_RULES, ProjectError, language_of, without_comments

Step = tuple[str, ...]
YOSYS = ("-q", "-f", "verilog -sv")
_ENTITY = re.compile(r"^[ \t]*entity\s+(\w+)\s+is\b\s*(generic\s*\()?", re.IGNORECASE | re.MULTILINE)
_PORT = re.compile(r"^\s*\(?\s*(?:input|output|inout)\b[^;\n]*?(\w+)\s*(?:,|\)|$)", re.MULTILINE)
_SAFE = re.compile(r"[\w./+ -]+")  # it is written in a script of Yosys, which has commands that run others
_MOST_PASSES = 20
_MOST_MODULES = 500


@dataclass(frozen=True)
class Entity:
    name: str
    generics: tuple[tuple[str, str], ...]  # a name and its type


@dataclass(frozen=True)
class Mixed:
    """The steps that write the netlist, each made when the one before has run: iterate it as they are run."""

    root: pathlib.Path
    folder: str
    top: str
    vhdl: tuple[str, ...]
    libraries: Libraries
    verilog: tuple[str, ...]
    before: tuple[Step, ...]  # what makes the Verilog of a top module in VHDL
    made: tuple[str, ...]  # that Verilog
    entities: Mapping[str, Entity]  # by their names in lower case
    program: Callable[[str], str]

    @property
    def netlist(self) -> str:
        return f"{self.folder}/mixed.json"

    @property
    def script(self) -> str:
        return f'read_json "{self.netlist}"; '

    def __iter__(self) -> Iterator[Step]:
        yield from self.before
        write = f"hierarchy -top {self._top()}; proc; write_json {self.netlist}"
        yield (self.program("yosys"), *YOSYS, "-p", write, *self.made, *self.verilog)
        names: dict[tuple, str] = {}  # of the modules made, by the entity and its generics
        for _ in range(_MOST_PASSES):
            netlist = json.loads((self.root / self.netlist).read_text(encoding="utf-8"))
            if not (missing := self._missing(netlist["modules"])):
                return
            new = []
            for key in dict.fromkeys(_wanted(cell, self.entities) for cell in missing):
                if key not in names:
                    names[key] = f"{key[0]}_B{len(names) + 1}"  # as GHDL names an architecture of it: the diagram leaves that out
                    yield self._to_verilog(key, names[key])
                    self._rename(key[0], names[key])
                    new.append(self._file(names[key]))
            if len(names) > _MOST_MODULES:
                raise ProjectError(f"more than {_MOST_MODULES} modules in VHDL are used from Verilog")
            for cell in missing:
                name = names[_wanted(cell, self.entities)]
                _use(cell, name, _PORT.findall(_header((self.root / self._file(name)).read_text(encoding="utf-8"), name)))
            (self.root / self.netlist).write_text(json.dumps(netlist), encoding="utf-8")
            # `hierarchy` left out what nothing used yet
            yield (self.program("yosys"), "-q", "-p", f"{self.script}read_verilog -sv -nooverwrite {_quoted([*new, *self.verilog])}; {write}")
        raise ProjectError("the modules in VHDL and in Verilog use each other without an end")

    def _top(self) -> str:
        """As GHDL spells it, for one in VHDL: its versions do not agree on the letters' case."""
        texts = [(self.root / made).read_text(encoding="utf-8") for made in self.made]
        spelled = (re.search(rf"^module ({self.top})\b", text, re.IGNORECASE | re.MULTILINE) for text in texts)
        return next((found[1] for found in spelled if found), self.top)

    def _missing(self, modules: dict) -> list[dict]:
        cells = [cell for module in modules.values() for cell in module["cells"].values()]
        return [cell for cell in cells if cell["type"] not in modules and cell["type"].lower() in self.entities]

    def _to_verilog(self, key: tuple, name: str) -> Step:
        entity, generics = key
        given = [f"-g{generic}={value}" for generic, value in generics]
        return to_verilog(self.program("ghdl"), entity, self.vhdl, self.libraries, self.folder, self._file(name), "-Wno-binding", *given)

    def _file(self, name: str) -> str:
        return f"{self.folder}/{name}.v"

    def _rename(self, entity: str, name: str) -> None:
        file = self.root / self._file(name)
        text = re.sub(rf"^module {entity}\b", f"module {name}", file.read_text(encoding="utf-8"), flags=re.IGNORECASE | re.MULTILINE)
        file.write_text(text, encoding="utf-8")


def to_verilog(ghdl: str, top: str, files: tuple[str, ...], libraries: Libraries, folder: str, made: str, *more: str) -> Step:
    return (ghdl, "synth", *VHDL_RULES, f"--workdir={folder}", "--out=verilog", *more, f"-o={made}", *libraries.arguments(files, top), "-e", top)


def entities_of(texts: Mapping[str, str]) -> dict[str, Entity]:
    code = [without_comments(path, text) for path, text in texts.items() if language_of(path) == VHDL]
    return {match[1].lower(): Entity(match[1], _generics(text, match) if match[2] else ()) for text in code for match in _ENTITY.finditer(text)}


def _generics(text: str, entity: re.Match) -> tuple[tuple[str, str], ...]:
    """Of "generic (N, M : integer := 3; Fast : boolean)"."""
    found = []
    for said in text[entity.end() : closing(text, entity.end())].split(";"):
        names, _, kind = said.partition(":")
        found += [(name.split()[-1], kind.partition(":=")[0].strip()) for name in names.split(",") if name.strip()]
    return tuple(found)


def closing(text: str, at: int) -> int:
    """Where the parenthesis opened before `at` closes."""
    depth = 1
    for at in range(at, len(text)):
        depth += (text[at] == "(") - (text[at] == ")")
        if depth == 0:
            return at
    return len(text)


def _wanted(cell: dict, entities: Mapping[str, Entity]) -> tuple[str, tuple[tuple[str, str], ...]]:
    """The entity's name in lower case, and its generics with their values as GHDL takes them."""
    name = cell["type"].lower()
    return name, tuple(generic(entities[name], said, value) for said, value in sorted(cell.get("parameters", {}).items()))


def generic(entity: Entity, said: str, value: str) -> tuple[str, str]:
    """`said`: its name, or "$2" for the second one."""
    place = int(said[1:]) - 1 if re.fullmatch(r"\$[1-9]\d{0,3}", said) else -1
    by_name = {name.lower(): (name, kind) for name, kind in entity.generics}
    found = entity.generics[place] if 0 <= place < len(entity.generics) else by_name.get(said.lower())
    if found is None:
        raise ProjectError(f"{entity.name} has no generic {said}")
    name, kind = found
    return name, _as_vhdl(kind, value, f"{entity.name}: its generic {name}")


def _as_vhdl(kind: str, value: str, what: str) -> str:
    """`value`: bits, or a text, to which Yosys adds a space when it could be taken for bits."""
    kind = re.match(r"[\w.]*", kind.lower())[0].rpartition(".")[2]
    if kind == "string":
        return value[:-1] if not value.strip("01xz ") else value
    if not value or value.strip("01"):
        raise ProjectError(f"{what} cannot be {value!r}")
    if kind in ("integer", "natural", "positive"):
        number = int(value, 2)
        return str(number - (1 << len(value)) if len(value) >= 32 and value[0] == "1" else number)
    if kind == "boolean":
        return "true" if "1" in value else "false"
    if kind in ("std_logic", "std_ulogic", "bit"):
        return f"'{value[-1]}'"
    if kind.endswith("vector") or kind in ("signed", "unsigned"):
        return value
    raise ProjectError(f"{what} is a {kind}, which Verilog cannot give")


def _use(cell: dict, name: str, ports: list[str]) -> None:
    """It is of that module now, whose ports are named without a care for their letters' case in VHDL."""
    spelled = {port.lower(): port for port in ports}
    cell["type"], cell["parameters"] = name, {}
    cell["connections"] = {spelled.get(pin.lower(), pin): bits for pin, bits in cell["connections"].items()}
    for made_before in ("port_directions", "parameter_default_values"):
        cell.pop(made_before, None)


def _header(verilog: str, name: str) -> str:
    return verilog.partition(f"module {name}")[2].partition(");")[0] + ")"


def _quoted(files: list[str]) -> str:
    if wrong := next((file for file in files if not _SAFE.fullmatch(file)), None):
        raise ProjectError(f"{wrong!r}: in a design of two languages, a file's name has letters, digits, spaces and . _ + - only")
    return " ".join(f'"{file}"' for file in files)
