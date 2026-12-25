"""How a test bench is simulated: GHDL runs one in VHDL, Icarus Verilog one in Verilog. Each step is a command line,
run from the project's folder. Pure."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from candide.plugins.hdl_project import Bench, is_vhdl

FOLDER = "build/sim"
_PICOSECONDS = {"fs": 0, "ps": 1, "ns": 10**3, "us": 10**6, "ms": 10**9, "s": 10**12}


@dataclass(frozen=True)
class Simulation:
    folder: str  # what it makes goes there
    waves: str
    library: str  # where the compiled files are listed: one of an older run would name files that are gone
    writes: tuple[tuple[str, str], ...]  # files made before it, and their text
    steps: tuple[tuple[str, ...], ...]


def programs(bench: Bench) -> tuple[str, ...]:
    return ("ghdl",) if bench.is_vhdl else ("iverilog", "vvp")


def simulation(bench: Bench, files: list[str], stop: str, program: Callable[[str], str]) -> Simulation:
    folder = f"{FOLDER}/{bench.name}"
    waves = f"{folder}/{bench.name}.vcd"
    made = _by_ghdl if bench.is_vhdl else _by_icarus
    writes, steps = made(bench, [path for path in files if is_vhdl(path) == bench.is_vhdl], stop, program, folder, waves)
    return Simulation(folder, waves, f"{folder}/work-obj08.cf", writes, steps)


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
