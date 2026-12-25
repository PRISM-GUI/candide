"""An FPGA project's design as Yosys reads it, for its diagram and for a bitstream: GHDL turns VHDL into Verilog, the project's own
Python writes what Amaranth and LiteX make. Here its modules and wires: nothing is made for a chip."""

from __future__ import annotations

import pathlib
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core import fpga_tools
from candide.core.ansi import strip_ansi
from candide.core.runner import RunHandle, Runner
from candide.plugins.hdl_blocks import FOLDER, BlocksError, Design, read_design
from candide.plugins.hdl_project import PYTHON, VHDL, Project, ReadText, file_of_top, files_of, in_language, language_of
from candide.plugins.hdl_python import design_step

_NETLIST = f"{FOLDER}/design.json"
YOSYS = ("-q", "-f", "verilog -sv")
_MOST_BYTES = 200_000_000
_MOST_SECONDS = 300


def to_verilog(ghdl: str, top: str, files: list[str], folder: str, made: str) -> tuple[str, ...]:
    return (ghdl, "synth", "--std=08", f"--workdir={folder}", "--out=verilog", f"-o={made}", *files, "-e", top)


@dataclass(frozen=True)
class Reading:
    """How Yosys gets a design: what must run before it, what it runs first, and the files it is given."""

    top: str
    language: str
    before: tuple[tuple[str, ...], ...] = ()
    script: str = ""
    files: tuple[str, ...] = ()
    pins: str = ""  # the file of the pins, when the steps before write it


def reading(
    root: pathlib.Path, project: Project, folder: str, read_text: ReadText, program: Callable[[str], str], diagram: bool = False
) -> Reading:
    files = files_of(root, project.sources)
    source = file_of_top(root, project, files, read_text)
    language = language_of(source)
    ours = in_language(files, language)
    if language == VHDL:
        top, made = project.top.lower(), f"{folder}/design.v"  # GHDL names what it makes in lower case
        return Reading(top, language, (to_verilog(program("ghdl"), top, ours, folder, made),), files=(made,))
    if language == PYTHON:
        made = f"{folder}/{project.top}"
        before = design_step(root, ours, source, project, folder, program, diagram)
        return Reading(project.top, language, (before,), f"script {made}.ys; ", pins=f"{made}.pins" if project.platform else "")
    return Reading(project.top, language, files=tuple(ours))


def steps(design: Reading, program: Callable[[str], str]) -> list[tuple[str, ...]]:
    """`hierarchy` and `proc` rather than `prep`: that one refuses a design with a block of the chip, such as a PLL."""
    script = f"{design.script}hierarchy -top {design.top}; proc; write_json {_NETLIST}"
    return [*design.before, (program("yosys"), *YOSYS, "-p", script, *design.files)]


class RunsCode(BlocksError):
    """To read the design is to run the project's Python, and nobody asked for it."""


class HdlDesign:
    """Any thread. The design is read when asked, and again only when a source changed."""

    def __init__(self, root: pathlib.Path, runner: Runner, project: Callable[[], Project], program: Callable[[str], str]):
        self._root, self._runner, self._project, self._program = root, runner, project, program
        self._reading = threading.Lock()
        self._design: Design | None = None
        self._changes = 0
        self._handle: RunHandle | None = None
        self._stopped = False
        self._observers: list[Callable[[], None]] = []

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """`callback` is called when the sources changed."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def changed(self) -> None:
        self._changes += 1
        self._design = None
        for callback in list(self._observers):
            callback()

    def stop(self) -> None:
        self._stopped = True
        if (handle := self._handle) is not None:
            handle.cancel()

    def runs_code(self) -> bool:
        """Whether to read the design is to run the project's Python: so it is when that is not known."""
        try:
            project = self._project()
            files = files_of(self._root, project.sources)
            return language_of(file_of_top(self._root, project, files, self._runner.read_text)) == PYTHON
        except ValueError:
            return True

    def design(self, run_code: bool = False) -> Design:
        """RunsCode without `run_code`, for a design in Python that changed or was not read yet."""
        project = self._project()
        with self._reading:
            if (design := self._design) is None:
                changes = self._changes
                design = self._read(project, run_code)
                self._design = design if changes == self._changes else None
            return design

    def _read(self, project: Project, run_code: bool) -> Design:
        design = reading(self._root, project, FOLDER, self._runner.read_text, self._program, diagram=True)
        if design.language == PYTHON and not run_code:
            raise RunsCode("the code changed, and to read it again is to run it: Read Again does")
        (self._root / FOLDER).mkdir(parents=True, exist_ok=True)
        netlist = self._root / _NETLIST
        netlist.unlink(missing_ok=True)
        for step in steps(design, self._program):
            self._run(step)
        if not netlist.is_file():
            raise BlocksError("Yosys wrote no netlist")
        if netlist.stat().st_size > _MOST_BYTES:
            raise BlocksError("the design is too large to be shown")
        return read_design(netlist.read_bytes(), design.language)

    def _run(self, step: tuple[str, ...]) -> None:
        lines: list[str] = []
        if self._stopped:
            raise BlocksError("stopped")
        self._handle = handle = self._runner.run(list(step), self._root, lambda line: lines.append(strip_ansi(line)), fpga_tools.environment())
        try:
            code = handle.wait(_MOST_SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel()
            raise BlocksError(f"stopped: {pathlib.PurePath(step[0]).name} took more than {_MOST_SECONDS // 60} minutes") from None
        finally:
            self._handle = None
        if code != 0:
            raise BlocksError(next((line for line in lines if "error" in line.lower()), lines[-1] if lines else "it failed without a word"))
