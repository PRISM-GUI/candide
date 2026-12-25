"""An FPGA project's design as its modules and wires: GHDL turns VHDL into Verilog, Yosys reads it. Nothing is made for a
chip, and nothing of the project runs."""

from __future__ import annotations

import pathlib
import subprocess
import threading
from collections.abc import Callable

from candide.core import fpga_tools
from candide.core.ansi import strip_ansi
from candide.core.runner import RunHandle, Runner
from candide.plugins.hdl_blocks import FOLDER, BlocksError, Design, read_design
from candide.plugins.hdl_project import Project, files_of, is_vhdl, top_is_vhdl

_NETLIST = f"{FOLDER}/design.json"
_VERILOG = f"{FOLDER}/design.v"
YOSYS = ("-q", "-f", "verilog -sv")
_MOST_BYTES = 200_000_000
_MOST_SECONDS = 300


def to_verilog(ghdl: str, top: str, files: list[str], folder: str, made: str) -> tuple[str, ...]:
    return (ghdl, "synth", "--std=08", f"--workdir={folder}", "--out=verilog", f"-o={made}", *files, "-e", top)


def steps(top: str, files: list[str], vhdl: bool, program: Callable[[str], str]) -> list[tuple[str, ...]]:
    """`hierarchy` and `proc` rather than `prep`: that one refuses a design with a block of the chip, such as a PLL."""
    script = f"hierarchy -top {top}; proc; write_json {_NETLIST}"
    yosys = (program("yosys"), *YOSYS, "-p", script)
    if not vhdl:
        return [(*yosys, *files)]
    return [to_verilog(program("ghdl"), top, files, FOLDER, _VERILOG), (*yosys, _VERILOG)]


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

    def design(self) -> Design:
        project = self._project()
        with self._reading:
            if (design := self._design) is None:
                changes = self._changes
                design = self._read(project)
                self._design = design if changes == self._changes else None
            return design

    def _read(self, project: Project) -> Design:
        files = files_of(self._root, project.sources)
        vhdl = top_is_vhdl(self._root, project, files, self._runner.read_text)
        top = project.top.lower() if vhdl else project.top  # GHDL names what it makes in lower case
        (self._root / FOLDER).mkdir(parents=True, exist_ok=True)
        netlist = self._root / _NETLIST
        netlist.unlink(missing_ok=True)
        for step in steps(top, [path for path in files if is_vhdl(path) == vhdl], vhdl, self._program):
            self._run(step)
        if not netlist.is_file():
            raise BlocksError("Yosys wrote no netlist")
        if netlist.stat().st_size > _MOST_BYTES:
            raise BlocksError("the design is too large to be shown")
        return read_design(netlist.read_bytes(), vhdl)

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
