"""An FPGA project's own file, fpga.toml: its top module, its sources and its test benches. It names files and never a
command. Pure, but for reading the project."""

from __future__ import annotations

import pathlib
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace

from candide.core.workspace import names_a_project_file
from candide.plugins import hdl_cocotb

FILE = "fpga.toml"
VHDL, VERILOG, PYTHON = "vhdl", "verilog", "python"  # Python: Amaranth and Migen, which make Verilog
MIXED = "mixed"  # a design in both VHDL and Verilog
_LANGUAGES = {".vhd": VHDL, ".vhdl": VHDL, ".v": VERILOG, ".sv": VERILOG, ".py": PYTHON}
_HEADERS = (".vh", ".svh")  # Verilog that other files include: no source of its own
STOP = "1 ms"  # of simulated time: a test bench in VHDL or Verilog whose clock never stops would fill the disk
BUILD = "build"  # what Candide makes goes there: none of it is a source
CACHE_TAG = "Signature: 8a477f597d28d172789f06886806bc55\n# Made by Candide: it can be deleted.\n"  # of a CACHEDIR.TAG
MOST_FILES = 5_000
# For GHDL: what the other tools take too. Synopsys's std_logic_unsigned, and shared variables, as memories with two ports are written.
VHDL_RULES = ("--std=08", "-fsynopsys", "-frelaxed")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TIME = re.compile(r"(\d{1,12}) ?(fs|ps|ns|us|ms|s)")
_UNITS = {"fs": -15, "ps": -12, "ns": -9, "us": -6, "ms": -3, "s": 0}  # of a time of fpga.toml: its exponent in seconds
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_PLATFORM = re.compile(r"[A-Za-z_][\w.]*:[A-Za-z_]\w*")
_KEYS = {"top": str, "sources": list, "tests": list, "stop": str, "board": str, "chip": str, "pins": str, "platform": str, "proof_steps": int, "libraries": dict, "clock": float, "free_pins": list}
# What the chip starts from or is loaded by, as the SPI flash ("mspi"), when the design does not take its pins: Gowin's names.
FREE_PINS = ("jtag", "sspi", "mspi", "ready", "done", "reconfign", "cpu", "i2c")
_FASTEST = 2000
_THE_LANGUAGES_OWN = ("ieee", "std", "work")  # libraries of VHDL
_KINDS = {str: "text", list: "list of texts", int: "number", float: "number", dict: "table"}
_ENTITY = re.compile(r"^[ \t]*entity\s+(\w+)\s+is\b(.*?)\bend\b", re.IGNORECASE | re.MULTILINE | re.DOTALL)
_MODULE = re.compile(r"^[ \t]*module\s+(?:automatic\s+)?(\w+)\s*(#\s*\(.*?\)\s*)?(\(\s*[^\s)])?", re.MULTILINE | re.DOTALL)
_CLASS = re.compile(r"^class\s+(\w+)\b", re.MULTILINE)
_SIMULATES = re.compile(r"\b(?:Simulator|run_simulation)\s*\(")
_IMPORTS_HDL = re.compile(r"^\s*(?:from|import)\s+(?:amaranth|migen|litex)\b", re.MULTILINE)
_VHDL_COMMENT = re.compile(r"--[^\n]*")
_VERILOG_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)

ReadText = Callable[[pathlib.Path], str | None]


class ProjectError(ValueError):
    """fpga.toml cannot be used; the message says why."""


@dataclass(frozen=True)
class Project:
    top: str
    sources: tuple[str, ...]  # patterns, relative to the project
    tests: tuple[str, ...] = ()
    stop: str = ""  # a time of the simulation to end it at; STOP in VHDL and Verilog, none in Python, whose simulations end themselves
    board: str = ""  # the name of one of Candide's boards, or of the user's own
    chip: str = ""  # for a board sold with several
    pins: str = ""  # the file that says which pin is which port
    platform: str = ""  # of a design in Python, in place of `pins`: "module:name" of what makes the board's description
    no_top: str = ""  # why there is no top module, of a project without the file
    needs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # there too: the files of a test bench, by its own; else all of them
    proof_steps: int = 0  # how many steps of the clock a proof looks at; 0: the usual
    clock: float = 0  # MHz, that the chip must reach; 0: what the platform says, else the board's own clock
    free_pins: tuple[str, ...] | None = None  # of the chip's own (FREE_PINS), those the design uses; None: those the platform says
    libraries: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # of VHDL: the patterns of the files of each, by its name in lower case


@dataclass(frozen=True)
class Bench:
    """A module of the test files that has no port: nothing outside drives it."""

    name: str
    path: str
    line: int  # from 0
    module: str = ""  # in VHDL and Verilog, when `name` is another: two lessons of a course may each have a "tb"
    design: str = ""  # the module that a file with cocotb's tests drives; none: which is not known
    cocotb: bool = False
    proof: bool = False  # no test bench: a module whose assertions are proved, or a .sby file
    written: tuple[hdl_cocotb.Written, ...] = ()  # the tests a file with cocotb's writes, each a row of the Tests panel

    @property
    def language(self) -> str:
        return language_of(self.path)

    @property
    def unit(self) -> str:
        """What is simulated."""
        return self.design or self.module or self.name


def read_project(root: pathlib.Path) -> Project:
    """What the file says. Without sources there, they are to be found, and so is the top module when it has none either."""
    try:
        said = tomllib.loads((root / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProjectError(f"{FILE}: {error}") from error
    if unknown := set(said) - set(_KEYS):
        raise ProjectError(f"{FILE}: unknown {', '.join(sorted(unknown))}; it takes {', '.join(_KEYS)}")
    for name, kind in _KEYS.items():
        if not isinstance(said.get(name, kind()), (int, float) if kind is float else kind):
            raise ProjectError(f"{FILE}: {name} is a {_KINDS[kind]}")
    if not _NAME.fullmatch(said.get("top", "")) and (said.get("sources") or said.get("top")):
        raise ProjectError(f"{FILE}: top is the name of a module")
    if not _TIME.fullmatch(said.get("stop", STOP)):
        raise ProjectError(f'{FILE}: stop is a time, as "1 ms"')
    for name in ("board", "chip"):
        if said.get(name) and not _WORD.fullmatch(said[name]):
            raise ProjectError(f"{FILE}: {name} is a name")
    if said.get("platform") and not _PLATFORM.fullmatch(said["platform"]):
        raise ProjectError(f'{FILE}: platform is a name in one of the project\'s modules, as "board:Platform"')
    pins = said.get("pins", "")
    if pins and not names_a_project_file(pins):
        raise ProjectError(f"{FILE}: pins: {pins!r} is not a file of the project")
    if not 0 < said.get("clock", 1) <= _FASTEST:
        raise ProjectError(f"{FILE}: clock is a number of MHz, as 48")
    if wrong := [name for name in said.get("free_pins", []) if name not in FREE_PINS]:
        raise ProjectError(f"{FILE}: free_pins: {wrong[0]!r} is none of {', '.join(FREE_PINS)}")
    libraries = _libraries(said.get("libraries", {}))
    sources = _patterns(said, "sources")
    if sources:
        sources = (*(pattern for patterns in libraries.values() for pattern in patterns), *sources)
    return Project(
        said.get("top", ""), sources, _patterns(said, "tests"), said.get("stop", ""),
        said.get("board", ""), said.get("chip", ""), pins, said.get("platform", ""), proof_steps=max(said.get("proof_steps", 0), 0), libraries=libraries,
        clock=said.get("clock", 0), free_pins=None if "free_pins" not in said else tuple(said["free_pins"]),
    )


def _libraries(said: dict) -> dict[str, tuple[str, ...]]:
    for name, patterns in said.items():
        if not _NAME.fullmatch(name) or name.lower() in _THE_LANGUAGES_OWN or not isinstance(patterns, list):
            raise ProjectError(f'{FILE}: libraries: {name!r} is no library with its files, as maths = ["lib/maths/*.vhd"]')
    return {name.lower(): _patterns(said, name, "libraries: ") for name in said}


def _patterns(said: dict, name: str, of: str = "") -> tuple[str, ...]:
    patterns = said.get(name, [])
    if wrong := [each for each in patterns if not isinstance(each, str) or not names_a_project_file(each)]:
        raise ProjectError(f"{FILE}: {of}{name}: {wrong[0]!r} is not a file of the project")
    return tuple(patterns)


def files_of(root: pathlib.Path, patterns: tuple[str, ...]) -> list[str]:
    """The VHDL, Verilog and Python files, in the patterns' order; none that a link takes out of the project."""
    whole, found = root.resolve(), {}
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            name = path.relative_to(root).as_posix()
            if is_source(name) and _is_in(path, whole):
                found[_argument(name)] = None
            if len(found) > MOST_FILES:
                raise ProjectError(f"{FILE}: {pattern!r} is more than {MOST_FILES} files")
    return list(found)


def _is_in(path: pathlib.Path, root: pathlib.Path) -> bool:
    return path.is_file() and path.resolve().is_relative_to(root)


def _argument(path: str) -> str:
    """No tool takes it for an option."""
    return path if path[0].isalnum() or path[0] == "_" else f"./{path}"


def language_of(path: str) -> str:
    return _LANGUAGES.get(pathlib.PurePath(path).suffix.lower(), "")


def is_source(path: str) -> bool:
    return bool(language_of(path)) and not path.startswith(f"{BUILD}/")


def is_header(path: str) -> bool:
    return path.lower().endswith(_HEADERS)


def include_arguments(files: Iterable[str]) -> list[str]:
    """The folders of `files`, once each, for a program that looks there for what they include."""
    return [f"-I{place}" for place in dict.fromkeys(path.rpartition("/")[0] or "." for path in files)]


def time_in_units(time: str, unit: str) -> int:
    """How many `unit` is a time of fpga.toml, "1 ms"; the fraction of one is left out."""
    number, said = re.fullmatch(r"(\d+) ?(\w+)", time).groups()
    apart = _UNITS[said] - _UNITS[unit]
    return int(number) * 10**apart if apart >= 0 else int(number) // 10**-apart


def in_language(paths: Iterable[str], language: str) -> list[str]:
    return [path for path in paths if language_of(path) == language]


def benches(root: pathlib.Path, project: Project, read_text: ReadText) -> list[Bench]:
    found = [bench for path in files_of(root, project.tests) for bench in _benches_in(path, read_text(root / path) or "")]
    if any(bench.cocotb for bench in found):
        found = [replace(bench, design=_driven(root, project, bench.path, read_text)) if bench.cocotb else bench for bench in found]
    named = Counter(bench.name for bench in found)
    # In one design in VHDL or Verilog two modules of a name are a mistake, which the compiler says.
    apart = lambda bench: named[bench.name] > 1 and (bench.language == PYTHON or project.needs)
    return [replace(bench, name=_whole_name(bench.path), module=bench.name) if apart(bench) else bench for bench in found]


def _driven(root: pathlib.Path, project: Project, path: str, read_text: ReadText) -> str:
    files = [each for each in files_of(root, project.needs.get(path) or project.sources) if language_of(each) in (VHDL, VERILOG)]
    modules = [name for each in files for name in modules_with_ports(each, read_text(root / each) or "")]
    return hdl_cocotb.driven(path, modules, project.top, lambda name: read_text(root / name))


def _whole_name(path: str) -> str:
    return pathlib.PurePath(path).with_suffix("").as_posix().replace("/", ".")


def declares(path: str, text: str, name: str) -> bool:
    return module_at(path, without_comments(path, text), name) is not None


def is_bench(path: str, text: str) -> bool:
    """A file in VHDL or Verilog with a test bench and nothing of a design."""
    return language_of(path) in (VHDL, VERILOG) and bool(_benches_in(path, text)) and not modules_with_ports(path, text)


def modules_with_ports(path: str, text: str) -> list[str]:
    """Those of a file in VHDL or Verilog that are no test bench."""
    code, tests = without_comments(path, text), {bench.name for bench in _benches_in(path, text)}
    names = [match[1] for match in {VHDL: _ENTITY, VERILOG: _MODULE}[language_of(path)].finditer(code)]
    return [name for name in names if name not in tests and name.lower() not in tests]


def module_at(path: str, code: str, name: str) -> int | None:
    """Where the module of that name begins in a file without its comments; in VHDL its letters' case does not matter."""
    language = language_of(path)
    declared = {VHDL: _ENTITY, VERILOG: _MODULE}.get(language, _CLASS)
    same = str.lower if language == VHDL else str
    return next((match.start(1) for match in declared.finditer(code) if same(match[1]) == same(name)), None)


def without_comments(path: str, text: str) -> str:
    comment = {VHDL: _VHDL_COMMENT, VERILOG: _VERILOG_COMMENT}.get(VERILOG if is_header(path) else language_of(path))
    return text if comment is None else _blanked(comment, text)


def classes_of(text: str) -> list[str]:
    return _CLASS.findall(text)


def file_of_top(root: pathlib.Path, project: Project, files: list[str], read_text: ReadText) -> str:
    if project.no_top:
        raise ProjectError(project.no_top)
    for path in files:
        if declares(path, read_text(root / path) or "", project.top):
            return path
    raise ProjectError(f"no module named {project.top} in the sources of {FILE}")


def simulates(text: str) -> bool:
    """Whether a file in Python runs a simulation of Amaranth or Migen."""
    return bool(_IMPORTS_HDL.search(text) and _SIMULATES.search(text))


def describes_hardware(text: str) -> bool:
    return bool(_IMPORTS_HDL.search(text))


def _benches_in(path: str, text: str) -> list[Bench]:
    if language_of(path) == PYTHON and (at := hdl_cocotb.first_test(text)) is not None:
        return [Bench(pathlib.PurePath(path).stem, path, text.count("\n", 0, at), cocotb=True, written=tuple(hdl_cocotb.written_in(text)))]
    if language_of(path) == PYTHON:
        found = [(pathlib.PurePath(path).stem, _SIMULATES.search(text).start())] if simulates(text) else []
    elif language_of(path) == VHDL:
        code = _blanked(_VHDL_COMMENT, text)
        # GHDL names what it makes in lower case.
        found = [(match[1].lower(), match.start(1)) for match in _ENTITY.finditer(code) if not re.search(r"\bport\b", match[2], re.IGNORECASE)]
    else:
        code = _blanked(_VERILOG_COMMENT, text)
        found = [(match[1], match.start(1)) for match in _MODULE.finditer(code) if match[3] is None]
    return [Bench(name, path, text.count("\n", 0, at)) for name, at in found]


def _blanked(comment: re.Pattern, text: str) -> str:
    """Without its comments, every line where it was."""
    return comment.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)
