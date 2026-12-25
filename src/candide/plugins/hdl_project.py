"""An FPGA project's own file, fpga.toml: its top module, its sources and its test benches. It names files and never a
command. Pure, but for reading the project."""

from __future__ import annotations

import pathlib
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.workspace import names_a_project_file

FILE = "fpga.toml"
VHDL, VERILOG = frozenset({".vhd", ".vhdl"}), frozenset({".v", ".sv"})
BUILD = "build"  # what Candide makes goes there: none of it is a source
MOST_FILES = 5_000
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TIME = re.compile(r"(\d{1,12}) ?(fs|ps|ns|us|ms|s)")
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_KEYS = {"top": str, "sources": list, "tests": list, "stop": str, "board": str, "chip": str, "pins": str}
_ENTITY = re.compile(r"^[ \t]*entity\s+(\w+)\s+is\b(.*?)\bend\b", re.IGNORECASE | re.MULTILINE | re.DOTALL)
_MODULE = re.compile(r"^[ \t]*module\s+(?:automatic\s+)?(\w+)\s*(#\s*\(.*?\)\s*)?(\(\s*[^\s)])?", re.MULTILINE | re.DOTALL)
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
    stop: str = "1 ms"  # of simulated time: a test bench whose clock never stops would fill the disk
    board: str = ""  # the name of one of Candide's boards, or of the user's own
    chip: str = ""  # for a board sold with several
    pins: str = ""  # the file that says which pin is which port


@dataclass(frozen=True)
class Bench:
    """A module of the test files that has no port: nothing outside drives it."""

    name: str
    path: str
    line: int  # from 0

    @property
    def is_vhdl(self) -> bool:
        return pathlib.PurePath(self.path).suffix.lower() in VHDL


def read_project(root: pathlib.Path) -> Project:
    try:
        said = tomllib.loads((root / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProjectError(f"{FILE}: {error}") from error
    if unknown := set(said) - set(_KEYS):
        raise ProjectError(f"{FILE}: unknown {', '.join(sorted(unknown))}; it takes {', '.join(_KEYS)}")
    for name, kind in _KEYS.items():
        if not isinstance(said.get(name, kind()), kind):
            raise ProjectError(f"{FILE}: {name} is a {'text' if kind is str else 'list of texts'}")
    if not _NAME.fullmatch(said.get("top", "")):
        raise ProjectError(f"{FILE}: top is the name of a module")
    if not _TIME.fullmatch(said.get("stop", "1 ms")):
        raise ProjectError(f'{FILE}: stop is a time, as "1 ms"')
    for name in ("board", "chip"):
        if said.get(name) and not _WORD.fullmatch(said[name]):
            raise ProjectError(f"{FILE}: {name} is a name")
    pins = said.get("pins", "")
    if pins and not names_a_project_file(pins):
        raise ProjectError(f"{FILE}: pins: {pins!r} is not a file of the project")
    return Project(
        said["top"], _patterns(said, "sources"), _patterns(said, "tests"), said.get("stop", "1 ms"),
        said.get("board", ""), said.get("chip", ""), pins,
    )


def _patterns(said: dict, name: str) -> tuple[str, ...]:
    patterns = said.get(name, [])
    if wrong := [each for each in patterns if not isinstance(each, str) or not names_a_project_file(each)]:
        raise ProjectError(f"{FILE}: {name}: {wrong[0]!r} is not a file of the project")
    return tuple(patterns)


def files_of(root: pathlib.Path, patterns: tuple[str, ...]) -> list[str]:
    """The VHDL and Verilog files, in the patterns' order; none that a link takes out of the project."""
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


def is_source(path: str) -> bool:
    return pathlib.PurePath(path).suffix.lower() in VHDL | VERILOG and not path.startswith(f"{BUILD}/")


def is_vhdl(path: str) -> bool:
    return pathlib.PurePath(path).suffix.lower() in VHDL


def benches(root: pathlib.Path, project: Project, read_text: ReadText) -> list[Bench]:
    return [bench for path in files_of(root, project.tests) for bench in _benches_in(path, read_text(root / path) or "")]


def declares(path: str, text: str, name: str) -> bool:
    """Whether the file has the module of that name; in VHDL its letters' case does not matter."""
    if is_vhdl(path):
        return any(match[1].lower() == name.lower() for match in _ENTITY.finditer(_blanked(_VHDL_COMMENT, text)))
    return any(match[1] == name for match in _MODULE.finditer(_blanked(_VERILOG_COMMENT, text)))


def top_is_vhdl(root: pathlib.Path, project: Project, files: list[str], read_text: ReadText) -> bool:
    """simplify: the modules of the other language are left out: they are then blocks without an inside."""
    for path in files:
        if declares(path, read_text(root / path) or "", project.top):
            return is_vhdl(path)
    raise ProjectError(f"no module named {project.top} in the sources of {FILE}")


def _benches_in(path: str, text: str) -> list[Bench]:
    if is_vhdl(path):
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
