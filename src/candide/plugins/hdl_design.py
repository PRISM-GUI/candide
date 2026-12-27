"""An FPGA project's design as Yosys reads it, for its diagram and for a bitstream: GHDL turns VHDL into Verilog, the project's own
Python writes what Amaranth and LiteX make. Here its modules and wires: nothing is made for a chip."""

from __future__ import annotations

import dataclasses
import itertools
import logging
import pathlib
import subprocess
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core import fpga_tools
from candide.core.ansi import strip_ansi
from candide.core.files import is_own_file
from candide.core.runner import RunHandle, Runner
from candide.core.soc import Soc, read_soc
from candide.plugins.hdl_blocks import Design, read_design
from candide.plugins.hdl_netlist import FOLDER, BlocksError
from candide.plugins.hdl_libraries import Libraries, libraries_of
from candide.plugins.hdl_mixed import YOSYS, Mixed, entities_of, to_verilog
from candide.plugins.hdl_project import MIXED, PYTHON, VERILOG, VHDL, Project, ReadText, file_of_top, files_of, in_language, language_of
from candide.plugins.hdl_python import design_step

_NETLIST = f"{FOLDER}/design.json"
_SOC = f"{FOLDER}/soc/csr.json"  # where hdl_helper has LiteX put it
_MOST_BYTES = 200_000_000
_LOGGER = logging.getLogger(__name__)
_MOST_SECONDS = 300


@dataclass(frozen=True)
class Reading:
    """How Yosys gets a design: what must run before it, what it runs first, and the files it is given."""

    top: str
    language: str
    before: Iterable[tuple[str, ...]] = ()  # each is made when the one before has run
    script: str = ""
    files: tuple[str, ...] = ()
    pins: str = ""  # the file of the pins, when the steps before write it
    options: str = ""  # the file of the words a platform adds to the synthesis, written by the steps before; nobody checked them
    finds_top: bool = False  # Yosys does: GHDL's output has one, spelled in lower case or not after GHDL's version

    @property
    def top_option(self) -> str:
        """For `synth_...`, which finds it when it is not told."""
        return "" if self.finds_top else f" -top {self.top}"

    def then(self, steps: Iterable[tuple[str, ...]]) -> Iterable[tuple[str, ...]]:
        """`steps` too may be made when those before have run."""
        eager = isinstance(self.before, tuple) and isinstance(steps, (tuple, list))
        return (*self.before, *steps) if eager else itertools.chain(self.before, steps)


def reading(
    root: pathlib.Path, project: Project, folder: str, read_text: ReadText, program: Callable[[str], str], diagram: bool = False
) -> Reading:
    files = files_of(root, project.sources)
    source = file_of_top(root, project, files, read_text)
    language = language_of(source)
    ours = in_language(files, language)
    vhdl, verilog = tuple(in_language(files, VHDL)), tuple(in_language(files, VERILOG))
    libraries = libraries_of(root, project, vhdl, read_text)
    if language != PYTHON and vhdl and verilog:
        texts = {path: read_text(root / path) or "" for path in vhdl}
        return _mixed(root, project.top, language, folder, vhdl, libraries, verilog, texts, program)
    if language == VHDL:
        top, made = project.top.lower(), f"{folder}/design.v"
        return Reading(top, language, (to_verilog(program("ghdl"), top, vhdl, libraries, folder, made),), files=(made,), finds_top=True)
    if language == PYTHON:
        made = f"{folder}/{project.top}"
        before = design_step(root, ours, source, project, folder, program, diagram)
        pins, options = (f"{made}.pins", f"{made}.options") if project.platform else ("", "")
        return Reading(project.top, language, (before,), f"script {made}.ys; ", pins=pins, options=options)
    return Reading(project.top, language, files=tuple(ours))


def _mixed(root, top: str, language: str, folder: str, vhdl, libraries: Libraries, verilog, texts: dict[str, str], program) -> Reading:
    is_vhdl, made = language == VHDL, f"{folder}/design.v"
    top = top.lower() if is_vhdl else top
    before = (to_verilog(program("ghdl"), top, vhdl, libraries, folder, made, "-Wno-binding"),) if is_vhdl else ()
    steps = Mixed(root, folder, top, vhdl, libraries, verilog, before, (made,) if is_vhdl else (), entities_of(texts), program)
    return Reading(top, MIXED, steps, steps.script, finds_top=is_vhdl)


def steps(design: Reading, program: Callable[[str], str]) -> Iterable[tuple[str, ...]]:
    """`hierarchy` and `proc` rather than `prep`: that one refuses a design with a block of the chip, such as a PLL."""
    script = f"{design.script}hierarchy{design.top_option or ' -auto-top'}; proc; write_json {_NETLIST}"
    return design.then([(program("yosys"), *YOSYS, "-p", script, *design.files)])


def _soc_in(file: pathlib.Path) -> Soc | None:
    """A diagram without it is still one."""
    try:
        return read_soc(file.read_text(encoding="utf-8")) if file.is_file() and file.stat().st_size <= _MOST_BYTES else None
    except (OSError, ValueError) as error:
        _LOGGER.warning("%s is not understood: %s", file, error)
        return None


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

    def design(self, run_code: bool = False) -> Design:
        """RunsCode without `run_code`, for a design in Python that changed or was not read yet."""
        changes = self._changes  # before the project is read: what changes meanwhile is read again
        project = self._project()
        with self._reading:
            if (design := self._design) is None:
                design = self._read(project, run_code)
                self._design = design if changes == self._changes else None
            return design

    def _read(self, project: Project, run_code: bool) -> Design:
        design = reading(self._root, project, FOLDER, self._runner.read_text, self._program, diagram=True)
        if design.language == PYTHON and not run_code:
            raise RunsCode("the code changed, and to read it again is to run it: Read Again (fpga.read_design) does")
        (self._root / FOLDER).mkdir(parents=True, exist_ok=True)
        netlist, soc = self._root / _NETLIST, self._root / _SOC
        netlist.unlink(missing_ok=True)
        soc.unlink(missing_ok=True)
        for step in steps(design, self._program):
            self._run(step)
        if not netlist.is_file():
            raise BlocksError("Yosys wrote no netlist")
        if netlist.stat().st_size > _MOST_BYTES:
            raise BlocksError("the design is too large to be shown")
        read = lambda path: self._runner.read_text(self._root / path) if is_own_file(self._root, path) else None
        found = read_design(netlist.read_bytes(), design.language, read, files_of(self._root, project.sources))
        return dataclasses.replace(found, soc=_soc_in(soc))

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
