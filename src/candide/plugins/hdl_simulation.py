"""How a test bench is simulated: GHDL runs one in VHDL, Icarus Verilog one in Verilog, the project's Python one of Amaranth or
Migen. Each step is a command line, run from the project's folder."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import chain

from candide.plugins import hdl_cocotb
from candide.plugins.hdl_bench import Conversion, prepared
from candide.plugins.hdl_libraries import Libraries
from candide.plugins.hdl_mixed import Step, entities_of
from candide.plugins.hdl_project import PYTHON, STOP, VERILOG, VHDL, VHDL_RULES, Bench, ProjectError, ReadText, in_language
from candide.plugins.hdl_python import PROGRAM, import_folders, simulate_step

FOLDER = "build/sim"
_PICOSECONDS = {"fs": 0, "ps": 1, "ns": 10**3, "us": 10**6, "ms": 10**9, "s": 10**12}


@dataclass(frozen=True)
class Simulation:
    folder: str  # what it makes goes there
    waves: str
    earlier: str  # where the waves of the run before go
    each: str  # the folder with those of each simulation, for a test bench in Python that has several
    writes: tuple[tuple[str, str], ...]  # files made before it, and their text
    compiled: Iterable[Step]  # each made when the one before has run: iterate it as they are run
    run: Step
    own: frozenset[str] | None = None  # of a design in VHDL whose waves have names GHDL made up: those that are the project's


def programs(bench: Bench) -> tuple[str, ...]:
    if bench.cocotb:
        return (hdl_cocotb.PROGRAM,)
    return {VHDL: ("ghdl",), PYTHON: (PROGRAM,)}.get(bench.language, ("iverilog", "vvp"))


def simulation(
    root: pathlib.Path, bench: Bench, files: list[str], stop: str, program: Callable[[str], str], read_text: ReadText,
    libraries: Libraries = Libraries(), only: str = "",
) -> Simulation:
    folder = f"{FOLDER}/{bench.name}"
    waves = f"{folder}/{bench.name}.vcd"
    ours = in_language(files, bench.language)
    if bench.cocotb:
        writes, steps, before = *_by_cocotb(root, bench, files, stop or hdl_cocotb.STOP, program, folder, waves, libraries, only), None
    elif bench.language == PYTHON:
        writes, steps, before = (), (simulate_step(root, ours, bench.path, waves, stop, program),), None
    else:
        before = _before(root, bench, files, folder, program, read_text, libraries)
        ours = [before.made, *ours] if before else ours
        by_ghdl = bench.language == VHDL
        writes, steps = _by_ghdl(bench, ours, stop or STOP, program, folder, waves, libraries) if by_ghdl else _by_icarus(bench, ours, stop or STOP, program, folder, waves)
    return Simulation(folder, waves, f"{folder}/{bench.name}.before.vcd", f"{folder}/each", writes, chain(before or (), steps[:-1]), steps[-1], before and before.own)


def _by_cocotb(root: pathlib.Path, bench: Bench, files: list[str], stop: str, program, folder: str, waves: str, libraries: Libraries, only: str):
    vhdl, verilog = in_language(files, VHDL), in_language(files, VERILOG)
    if not bench.design:
        raise ProjectError("which module does it test? Name the file after it, as test_counter.py, or say the top one in fpga.toml")
    if vhdl and verilog:
        raise ProjectError("a design in both VHDL and Verilog is not simulated with cocotb")
    ours, simulator, writes = vhdl, "ghdl", ()
    if verilog:
        extra = f"{folder}/candide_waves.v"
        ours, simulator, writes = [extra, *verilog], "icarus", ((extra, _waves_module(bench.design, (root / waves).as_posix(), stop)),)
    program("ghdl" if vhdl else "iverilog")  # it is said when it is not there
    folders = import_folders(root, [bench.path])
    others, its_own = [path for path in vhdl if path in libraries.of], libraries.units.get(bench.design.lower())
    # cocotb has GHDL work in another folder: a file is found there by its whole name only
    imports = libraries.imports(program("ghdl"), (*VHDL_RULES, f"--workdir={folder}"), others) if others else ()
    before = [tuple(str((root / word).resolve()) if word in libraries.of else word for word in step) for step in imports]
    ours = [path for path in ours if libraries.of.get(path) == its_own]
    return writes, (
        *before,
        hdl_cocotb.step(program(hdl_cocotb.PROGRAM), simulator, bench.design, bench.path, folder, waves, stop, folders, ours, only),
    )


def _before(root: pathlib.Path, bench: Bench, files: list[str], folder: str, program, read_text: ReadText, libraries: Libraries) -> Conversion | None:
    if not (in_language(files, VHDL) and in_language(files, VERILOG)):
        return None
    texts = {path: read_text(root / path) or "" for path in files}
    return prepared(bench.path, files, root, folder, texts, entities_of(texts), program, libraries)


def _by_ghdl(bench: Bench, files: list[str], stop: str, program, folder: str, waves: str, libraries: Libraries):
    ghdl, how = program("ghdl"), (*VHDL_RULES, f"--workdir={folder}")
    where = libraries.where(folder, bench.unit)
    made = f"{folder}/{bench.name}"
    return (), (
        *libraries.imports(ghdl, how, files),
        (ghdl, "-m", *how, *where, "-o", made, bench.unit),
        (ghdl, "--elab-run", *how, *where, "-o", made, bench.unit, f"--vcd={waves}", "--vcd-enums", f"--stop-time={stop.replace(' ', '')}"),
    )


def _by_icarus(bench: Bench, files: list[str], stop: str, program, folder: str, waves: str):
    made, extra = f"{folder}/{bench.name}.vvp", f"{folder}/candide_waves.v"
    included = [f"-I{place}" for place in dict.fromkeys(path.rpartition("/")[0] or "." for path in files)]
    return ((extra, _waves_module(bench.unit, waves, stop)),), (
        (program("iverilog"), "-g2012", "-Wall", "-Wno-timescale", *included, "-s", bench.unit, "-s", "candide_waves",
         "-o", made, extra, *files),
        (program("vvp"), "-n", made),
    )


def _waves_module(bench: str, waves: str, stop: str) -> str:
    """Beside the test bench, so that it need not say where its waves go. Compiled first: after a file that lacks its last
    `endmodule`, the error would be said to be here. So it leaves no directive to the next files."""
    number, unit = re.fullmatch(r"(\d+) ?(\w+)", stop).groups()
    picoseconds = max(int(number) * _PICOSECONDS[unit], 1)
    return f"""`timescale 1ps / 1ps
module candide_waves;
  initial begin
    $dumpfile("{waves}");
    $dumpvars(0, {bench});
    #{picoseconds} $display("Stopped after {stop}: see stop in fpga.toml");
    $finish(0);
  end
endmodule
`resetall
"""
