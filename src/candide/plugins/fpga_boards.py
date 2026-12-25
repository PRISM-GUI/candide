"""The FPGA boards: a file of plain data for each (candide/boards, and the user's own beside settings.toml), and for each
family of chips the command lines that make its bitstream. A project names a board, never a command. Pure, but for
reading the boards."""

from __future__ import annotations

import json
import pathlib
import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.trust import user_settings
from candide.plugins.hdl_design import YOSYS, Reading

FOLDER = "build/board"
LOADER = "openFPGALoader"
_BUNDLED = pathlib.Path(__file__).parent.parent / "boards"
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_USB = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")
_KEYS = {"title", "family", "loader", "clock", "usb", "chips"}


class BoardError(ValueError):
    """The board cannot be used; the message says why."""


@dataclass(frozen=True)
class Board:
    name: str
    title: str
    family: str
    loader: str
    clock: int  # MHz
    usb: str  # vendor:product
    chips: dict[str, dict[str, str]]  # the first is the usual one

    def chip(self, name: str) -> dict[str, str]:
        names = list(self.chips)
        if name and name not in names:
            raise BoardError(f"the {self.title} has {_either(names)}, not {name}")
        return self.chips[name or names[0]]


@dataclass(frozen=True)
class Plan:
    folder: str
    bitstream: str
    report: str
    pins: str
    steps: Iterable[tuple[str, ...]]


@dataclass(frozen=True)
class _Job:
    """What a family makes its steps from; `made` is where they write, but for the ending."""

    design: Reading
    clock: int
    chip: dict[str, str]
    pins: str
    made: str
    report: str
    program: Callable[[str], str]

    def yosys(self, synth: str) -> tuple[str, ...]:
        return (self.program("yosys"), *YOSYS, "-p", f"{self.design.script}{synth} -json {self.made}.json", *self.design.files)

    @property
    def placed(self) -> tuple[str, ...]:
        return ("--freq", str(self.clock), "--report", self.report)


def _gowin(job: _Job):
    part = job.chip["part"]
    return ".fs", (
        job.yosys(f"synth_gowin{job.design.top_option} -family {job.chip['synth']}"),
        (job.program("nextpnr-himbaechel"), "-q", "--device", job.chip["device"], "--vopt", f"family={part}", "--vopt", f"cst={job.pins}",
         "--json", f"{job.made}.json", "--write", f"{job.made}.pnr.json", *job.placed),
        (job.program("gowin_pack"), "-c", "-d", part, "-o", f"{job.made}.fs", f"{job.made}.pnr.json"),
    )


def _ecp5(job: _Job):
    return ".bit", (
        job.yosys(f"synth_ecp5{job.design.top_option}"),
        (job.program("nextpnr-ecp5"), "-q", f"--{job.chip['size']}", "--package", job.chip["package"], "--speed", job.chip["speed"],
         "--lpf", job.pins, "--json", f"{job.made}.json", "--textcfg", f"{job.made}.config", *job.placed),
        (job.program("ecppack"), "--compress", "--input", f"{job.made}.config", "--bit", f"{job.made}.bit"),
    )


def _gatemate(job: _Job):
    return ".bit", (
        job.yosys(f"synth_gatemate{job.design.top_option} -luttree -nomx8"),
        (job.program("nextpnr-himbaechel"), "-q", f"--device={job.chip['device']}", "--router", "router2", "--vopt", f"ccf={job.pins}",
         "--vopt", f"out={job.made}.txt", "--json", f"{job.made}.json", *job.placed),
        (job.program("gmpack"), f"{job.made}.txt", f"{job.made}.bit"),
    )


@dataclass(frozen=True)
class _Family:
    steps: Callable[[_Job], tuple[str, tuple]]
    chip: frozenset[str]  # what a board says of a chip
    logic: str  # nextpnr's names for what a design uses most, and for the blocks of memory
    memory: str
    programs: tuple[str, ...]


_FAMILIES = {
    "gowin": _Family(_gowin, frozenset({"synth", "device", "part"}), "LUT4", "BSRAM", ("yosys", "nextpnr-himbaechel", "gowin_pack")),
    "ecp5": _Family(_ecp5, frozenset({"size", "package", "speed"}), "TRELLIS_COMB", "DP16KD", ("yosys", "nextpnr-ecp5", "ecppack")),
    "gatemate": _Family(_gatemate, frozenset({"device"}), "CPE_LT", "RAM_HALF", ("yosys", "nextpnr-himbaechel", "gmpack")),
}


def programs(board: Board) -> tuple[str, ...]:
    return (*_FAMILIES[board.family].programs, LOADER)


def folder_of(board: Board) -> str:
    return f"{FOLDER}/{board.name}"


def report_of(board: Board) -> str:
    return f"{folder_of(board)}/report.json"


def steps(board: Board, chip: dict[str, str], design: Reading, pins: str, program: Callable[[str], str]) -> Plan:
    """`pins`: the project's file; the one a platform writes comes before it."""
    folder, pins = folder_of(board), design.pins or pins
    job = _Job(design, board.clock, chip, pins, f"{folder}/{design.top}", report_of(board), program)
    ending, made = _FAMILIES[board.family].steps(job)
    return Plan(folder, job.made + ending, job.report, pins, design.then(made))


def load_steps(board: Board, bitstream: str, flash: bool, program: Callable[[str], str]) -> tuple[str, ...]:
    """Into the chip's memory, lost at power off; or into its flash, which it starts from."""
    return (program(LOADER), "-b", board.loader, *(["-f"] if flash else []), bitstream)


def detect_step(board: Board, program: Callable[[str], str]) -> tuple[str, ...]:
    return (program(LOADER), "-b", board.loader, "--detect")


def chip_found(board: Board, lines: list[str]) -> str:
    """The chip openFPGALoader names among those the board is sold with, or ""."""
    said = "\n".join(lines)
    return next((name for name, chip in board.chips.items() if chip.get("id") and chip["id"] in said), "")


def usb_rights(board: Board) -> list[str]:
    """For the user to read and run: Candide never does."""
    said = zip(("idVendor", "idProduct"), board.usb.split(":"))  # a vendor alone: all its boards
    rule = ", ".join([*(f'ATTRS{{{name}}}=="{number}"' for name, number in said), 'MODE="664"', 'GROUP="plugdev"', 'TAG+="uaccess"'])
    return [
        "On Linux an administrator must allow the board's USB once. In a terminal:",
        f"  echo '{rule}' | sudo tee /etc/udev/rules.d/70-{board.name}.rules",
        "  sudo udevadm control --reload && sudo udevadm trigger",
        "Then unplug the board and plug it in again.",
    ]


def report_text(report: str, family: str) -> str:
    """How full the chip is and how fast it could go, from nextpnr's report."""
    try:
        said, names = json.loads(report), _FAMILIES[family]
        logic, memory, clocks = said["utilization"][names.logic], said["utilization"].get(names.memory), said["fmax"].values()
        slowest = min(clocks, key=lambda clock: clock["achieved"] / clock["constraint"], default=None)
        full = f"{_part_of(logic):.1f} % of the chip's logic"
        full += f" and {_part_of(memory):.0f} % of its memory used" if memory and memory["used"] else " used"
        speed = "" if slowest is None else f"clock up to {slowest['achieved']:.0f} MHz ({slowest['constraint']:.0f} needed)"
    except (ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError):
        return ""
    return ", ".join(filter(None, [full, speed]))


def _part_of(use: dict) -> float:
    return 100 * use["used"] / use["available"]


# The files


def read_board(name: str) -> Board:
    files = _files()
    if name not in files:
        raise BoardError(f"no board named {name}; there are {', '.join(sorted(files))}")
    try:
        return _board(name, tomllib.loads(files[name].read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise BoardError(f"{files[name].name}: {error}") from error


def _files() -> dict[str, pathlib.Path]:
    """By name; the user's own take the place of Candide's."""
    return {path.stem: path for folder in (_BUNDLED, user_settings() / "boards") for path in sorted(folder.glob("*.toml"))}


def _board(name: str, said: dict) -> Board:
    if set(said) != _KEYS:
        raise ValueError(f"a board has {', '.join(sorted(_KEYS))}")
    if said["family"] not in _FAMILIES:
        raise ValueError(f"family is {_either(list(_FAMILIES))}")
    if type(said["clock"]) is not int or not 0 < said["clock"] < 1000:
        raise ValueError("clock is a number of MHz")
    if not _USB.fullmatch(str(said["usb"])):
        raise ValueError('usb is as "0403:6010"')
    chips = said["chips"]
    if not isinstance(chips, dict) or not chips:
        raise ValueError("chips has the chips the board is sold with")
    wanted = _FAMILIES[said["family"]].chip
    for chip in chips.values():
        if not isinstance(chip, dict) or not wanted <= set(chip):
            raise ValueError(f"a chip of this family has {', '.join(sorted(wanted))}")
    words = [name, said["loader"], *chips, *(value for chip in chips.values() for value in chip.values())]
    if wrong := [word for word in words if not isinstance(word, str) or not _WORD.fullmatch(word)]:
        raise ValueError(f"{wrong[0]!r} is not a plain word")
    return Board(name, str(said["title"]), said["family"], said["loader"], said["clock"], said["usb"], chips)


def _either(names: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
