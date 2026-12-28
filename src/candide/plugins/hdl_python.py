"""Designs in Python, Amaranth or LiteX (Migen): the command lines that simulate one and give it to Yosys, through hdl_helper in the
project's own Python; and what a project of theirs has when it says it in no fpga.toml."""

from __future__ import annotations

import glob
import pathlib
import re
from collections.abc import Callable, Iterable

from candide.core.python_env import PythonProject
from candide.core.python_packages import asked_by
from candide.plugins.hdl_project import (
    FILE, PYTHON, Project, ReadText, classes_of, describes_hardware, in_language, is_source, simulates,
)

HELPER = pathlib.Path(__file__).parent.parent / "hdl_helper" / "candide_hdl.py"
PROGRAM = "python"  # the project's own
LIBRARIES = {"amaranth": "Amaranth", "litex": "LiteX", "migen": "Migen"}
BOARD_FILE = "board.py"  # beside the design's top module...
PLATFORM = "board:Platform"  # ...and what fpga.toml calls it
_BOARDS = pathlib.Path(__file__).parent.parent / "templates" / "fpga_board"
_PROCESSOR = re.compile(r"\bSoC(?:Core|Mini)\b")
_MOST_MODULES = 20  # of a design whose top module is not found
_FEMTOSECONDS = {"fs": 1, "ps": 10**3, "ns": 10**6, "us": 10**9, "ms": 10**12, "s": 10**15}


def library_of(root: pathlib.Path, project: PythonProject | None) -> str:
    """The one a Python project says it needs, "" for none."""
    asked = asked_by(root, project) if project else {}
    return next((name for name in LIBRARIES if name in asked), "")


def board_text(library: str, board: str, chip: str) -> str:
    """The file that describes a board to a design in Python, as New Project writes it; "" when the library does not know the board's chip."""
    from jinja2 import Environment  # here: a window opens without it, and it is slow to import

    (file,) = (_BOARDS / ("amaranth" if library == "amaranth" else "litex") / "src").glob("*board.py*")
    if f"{board!r} %}}" not in file.name:  # "{% if board != 'gatemate_evb' %}board.py{% endif %}.jinja"
        return Environment(trim_blocks=True, lstrip_blocks=True).from_string(file.read_text(encoding="utf-8")).render(board=board, chip=chip)
    return ""


def simulate_step(root: pathlib.Path, sources: list[str], bench: str, waves: str, stop: str, program: Callable[[str], str]) -> tuple[str, ...]:
    until = ("--stop", str(_femtoseconds(stop))) if stop else ()
    return (*_helper(root, sources, program), "simulate", *until, bench, waves)


def design_step(
    root: pathlib.Path, sources: list[str], source: str, project: Project, folder: str, program: Callable[[str], str], diagram: bool = False
) -> tuple[str, ...]:
    """Writes <folder>/<top>.ys, and <top>.pins when the project names a platform."""
    platform = ("--platform", project.platform) if project.platform else ()
    return (*_helper(root, sources, program), "design", *platform, *(["--diagram"] if diagram else []), source, project.top, folder, project.top)


def _helper(root: pathlib.Path, sources: list[str], program: Callable[[str], str]) -> tuple[str, ...]:
    return (program(PROGRAM), "-u", str(HELPER), *(part for folder in import_folders(root, sources) for part in ("--path", folder)))


def _femtoseconds(time: str) -> int:
    number, unit = re.fullmatch(r"(\d+) ?(\w+)", time).groups()
    return int(number) * _FEMTOSECONDS[unit]


def makes_a_processor(texts: Iterable[str]) -> bool:
    """One of LiteX's: its first program is compiled with the design."""
    return any(_PROCESSOR.search(text) for text in texts)


def import_folders(root: pathlib.Path, sources: Iterable[str]) -> list[str]:
    """Where Python must look for the modules: the folder of each, or the one that holds its package."""
    found = {}
    for path in in_language(sources, PYTHON):
        folder = pathlib.PurePosixPath(path).parent
        while folder.name and (root / folder / "__init__.py").is_file():
            folder = folder.parent
        found[folder.as_posix()] = None
    return list(found)


def found_in(root: pathlib.Path, files: Iterable[str], read_text: ReadText, top: str = "") -> Project:
    """What a project without the file has: the test benches are the files that simulate, the top module is the only one that no
    other uses. When there are several, it says so rather than choose."""
    texts = {path: read_text(root / path) or "" for path in in_language(files, PYTHON) if is_source(path)}
    benches = [path for path, text in texts.items() if simulates(text)]
    designs = {path: text for path, text in texts.items() if describes_hardware(text) and path not in benches}
    tops = [top] if top else _tops("\n".join(designs.values()))
    return Project(
        top=tops[0] if len(tops) == 1 else "", sources=tuple(map(glob.escape, designs)), tests=tuple(map(glob.escape, benches)),
        no_top="" if len(tops) == 1 else _no_top(tops),
    )


def is_a_library(root: pathlib.Path, files: Iterable[str], read_text: ReadText) -> bool:
    """Many designs for others to import, as litex-boards, none of them simulated but by its tests: which one is built is not to be asked."""
    texts = {path: read_text(root / path) or "" for path in in_language(files, PYTHON) if is_source(path)}
    designs = "\n".join(filter(describes_hardware, texts.values()))
    simulated = any(simulates(text) for path, text in texts.items() if not pathlib.PurePosixPath(path).name.startswith("test_"))
    return len(_MODULE.findall(designs)) > _MOST_MODULES and not simulated and len(_tops(designs)) != 1


_MODULE = re.compile(r"^class\s+(\w+)\s*\([^)]*\b(?:Elaboratable|Component|Module|LiteXModule|SoC|SoCCore|SoCMini)\b", re.MULTILINE)


def _tops(text: str) -> list[str]:
    modules = _MODULE.findall(text)
    return [name for name in modules if len(re.findall(rf"\b{name}\b", text)) == modules.count(name) == 1 and name in classes_of(text)]


def _no_top(tops: list[str]) -> str:
    how = f'a file {FILE} with top = "..." says which'
    return f"{' or '.join(tops[:5])}{' or others' if len(tops) > 5 else ''}: any may be the top module, {how}" if tops else f"no top module was found: {how}"
