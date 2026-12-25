"""How a test bench is simulated: GHDL runs one in VHDL, Icarus Verilog one in Verilog, the project's Python one of Amaranth or
Migen. Each step is a command line, run from the project's folder."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import chain

from candide.plugins.hdl_bench import Conversion, prepared
from candide.plugins.hdl_mixed import Step, entities_of
from candide.plugins.hdl_project import PYTHON, STOP, VERILOG, VHDL, Bench, ReadText, in_language
from candide.plugins.hdl_python import PROGRAM, simulate_step

FOLDER = "build/sim"
_PICOSECONDS = {"fs": 0, "ps": 1, "ns": 10**3, "us": 10**6, "ms": 10**9, "s": 10**12}


@dataclass(frozen=True)
class Simulation:
    folder: str  # what it makes goes there
    waves: str
    earlier: str  # where the waves of the run before go
    each: str  # the folder with those of each simulation, for a test bench in Python that has several
    library: str  # where the compiled files are listed: one of an older run would name files that are gone
    writes: tuple[tuple[str, str], ...]  # files made before it, and their text
    compiled: Iterable[Step]  # each made when the one before has run: iterate it as they are run
    run: Step
    own: frozenset[str] | None = None  # of a design in VHDL whose waves have names GHDL made up: those that are the project's


def programs(bench: Bench) -> tuple[str, ...]:
    return {VHDL: ("ghdl",), PYTHON: (PROGRAM,)}.get(bench.language, ("iverilog", "vvp"))


def simulation(
    root: pathlib.Path, bench: Bench, files: list[str], stop: str, program: Callable[[str], str], read_text: ReadText
) -> Simulation:
    folder = f"{FOLDER}/{bench.name}"
    waves = f"{folder}/{bench.name}.vcd"
    ours = in_language(files, bench.language)
    if bench.language == PYTHON:
        writes, steps, before = (), (simulate_step(root, ours, bench.path, waves, stop, program),), None
    else:
        before = _before(root, bench, files, folder, program, read_text)
        ours = [before.made, *ours] if before else ours
        writes, steps = (_by_ghdl if bench.language == VHDL else _by_icarus)(bench, ours, stop or STOP, program, folder, waves)
    return Simulation(folder, waves, f"{folder}/{bench.name}.before.vcd", f"{folder}/each", f"{folder}/work-obj08.cf", writes, chain(before or (), steps[:-1]), steps[-1], before and before.own)


def _before(root: pathlib.Path, bench: Bench, files: list[str], folder: str, program, read_text: ReadText) -> Conversion | None:
    if not (in_language(files, VHDL) and in_language(files, VERILOG)):
        return None
    texts = {path: read_text(root / path) or "" for path in files}
    return prepared(bench.path, files, root, folder, texts, entities_of(texts), program)


def _by_ghdl(bench: Bench, files: list[str], stop: str, program, folder: str, waves: str):
    ghdl, how = program("ghdl"), ("--std=08", f"--workdir={folder}")
    made = f"{folder}/{bench.name}"
    return (), (
        (ghdl, "-i", *how, *files),
        (ghdl, "-m", *how, "-o", made, bench.name),
        (ghdl, "--elab-run", *how, "-o", made, bench.name, f"--vcd={waves}", "--vcd-enums", f"--stop-time={stop.replace(' ', '')}"),
    )


def _by_icarus(bench: Bench, files: list[str], stop: str, program, folder: str, waves: str):
    made, extra = f"{folder}/{bench.name}.vvp", f"{folder}/candide_waves.v"
    included = [f"-I{place}" for place in dict.fromkeys(path.rpartition("/")[0] or "." for path in files)]
    return ((extra, _waves_module(bench.name, waves, stop)),), (
        (program("iverilog"), "-g2012", "-Wall", "-Wno-timescale", *included, "-s", bench.name, "-s", "candide_waves",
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
