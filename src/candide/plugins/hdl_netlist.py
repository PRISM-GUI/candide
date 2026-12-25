"""What a diagram of a design is made of, and how the cells of Yosys's netlist are read. Pure."""

from __future__ import annotations

import re
from dataclasses import dataclass

from candide.core.workspace import names_a_project_file

FOLDER = "build/blocks"
CLOCK_PINS = {"CLK", "RD_CLK", "WR_CLK", "ARST", "SRST", "TRG"}


class BlocksError(ValueError):
    """There is no diagram; the message says why."""


@dataclass(frozen=True)
class Port:
    name: str
    direction: str  # in, out or inout
    width: int
    clock: str = ""  # the clock or reset it is on, when that has another name

    def __str__(self) -> str:
        return f"{self.name} [{self.width}]" if self.width > 1 else f"{self.name} = {self.clock}" if self.clock else self.name


@dataclass(frozen=True)
class Box:
    name: str
    kind: str  # input, output: a port of the module shown; module; outside: a block of the chip; logic: written in the module
    title: str = ""
    module: str = ""  # its key in the design
    ports: tuple[Port, ...] = ()
    registers: tuple[str, ...] = ()
    path: str = ""
    line: int = 0  # from 0


@dataclass(frozen=True)
class Wire:
    source: int  # a box
    target: int
    names: tuple[str, ...]


@dataclass(frozen=True)
class Module:
    title: str
    ports: tuple[Port, ...]
    boxes: tuple[Box, ...]
    wires: tuple[Wire, ...]
    everywhere: tuple[str, ...]  # clocks and resets: the boxes list them, a wire is drawn only to what reads a clock as data

    def everywhere_text(self) -> str:
        drawn = {name for wire in self.wires for name in wire.names}
        return ", ".join(f"{name} (but where it is data)" if name in drawn else name for name in self.everywhere)


def is_register(cell: dict) -> bool:
    return cell["type"].endswith(("ff", "ffe", "ffsr", "dlatch"))


def bits_of(cell: dict, direction: str) -> list:
    return [bit for pin, bits in cell["connections"].items() if cell["port_directions"][pin] == direction for bit in bits]


def signal_name(said: str) -> str:
    """The signal of a wire's name, that of `Port` and `_part`: "led" of "led [4]", "led[2:0]" and "2 bits of led"."""
    return re.sub(r"^\d+ bits of |\s?\[[\d:]+\]$", "", said)


def place_of(cell: dict) -> tuple[str, int]:
    """Where the code says it: "a.vhd:14.2-14.9|…", "a.py:14" of Amaranth, or nowhere for a file Candide made or one that is not the project's."""
    match = re.match(r"([^|]+?):(\d+)(?:\.\d+|\||$)", str(cell["attributes"].get("src", "")))
    if match is None or not names_a_project_file(match[1]) or match[1].startswith(f"{FOLDER}/"):
        return "", 0
    return match[1], max(int(match[2]) - 1, 0)
