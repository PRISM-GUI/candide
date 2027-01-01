"""The FPGA boards: a file of plain data for each (candide/boards, and the user's own beside settings.toml), and for each
family of chips the command lines that make its bitstream. A project names a board, never a command. Pure, but for
reading the boards."""

from __future__ import annotations

import json
import pathlib
import re
import tomllib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace

from candide.core.extensions import files_of
from candide.plugins.chip_reader import PLACED, REPORT
from candide.plugins.fpga_pins import Pins, read_pins
from candide.plugins.hdl_design import YOSYS, Reading
from candide.plugins.hdl_project import FREE_PINS

FOLDER = "build/board"
LOADER = "openFPGALoader"
ICEPROG = "iceprog"  # knows the boards of the iCE40 without a name, those with a single serial port too
_MOST_SAID = 5
_OURS = {"-top": 1, "-json": 1, "-family": 1, "-device": 1, "-edif": 1, "-vlog": 1, "-vout": 1}  # of the synthesis, with how many words after it
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_CLOCK = re.compile(r"clock=\d{1,4}(?:\.\d{1,9})?")  # MHz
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
    pins: Pins = Pins()
    only_flash: bool = False  # its USB does not reach the chip's own memory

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
    options: str = ""  # the file of what the platform adds to the synthesis
    placed: str = ""  # the file of where each cell is


@dataclass(frozen=True)
class Asked:
    """What fpga.toml says of the build; the platform of a design in Python says the rest."""

    clock: float = 0  # MHz; 0: not said
    free_pins: tuple[str, ...] | None = None


@dataclass(frozen=True)
class _Job:
    """What a family makes its steps from; `made` is where they write, but for the ending."""

    design: Reading
    clock: float
    chip: dict[str, str]
    pins: str
    made: str
    report: str
    program: Callable[[str], str]
    options: tuple[str, ...] = ()  # of the platform, checked
    free_pins: tuple[str, ...] = ()  # the chip's own that the design uses

    def yosys(self, synth: str) -> tuple[str, ...]:
        synth = " ".join([synth, *(option for option in self.options if option not in synth.split())])
        return (self.program("yosys"), *YOSYS, "-p", f"{self.design.script}{synth} -json {self.made}.json", *self.design.files)

    @property
    def placed(self) -> tuple[str, ...]:
        return ("--write", f"{self.made}{PLACED}", "--freq", f"{self.clock:g}", "--report", self.report)


def _gowin_words(chip: dict[str, str]) -> tuple[str, ...]:
    return ("--device", chip["device"], "--vopt", f"family={chip['part']}")


def _gowin(job: _Job):
    part = job.chip["part"]
    return ".fs", (
        job.yosys(f"synth_gowin{job.design.top_option} -family {job.chip['synth']}"),
        (job.program("nextpnr-himbaechel"), "-q", *chip_words("gowin", job.chip), "--vopt", f"cst={job.pins}", *_freed_as_placed(job), "--json", f"{job.made}.json", *job.placed),
        (job.program("gowin_pack"), "-c", *(f"--{name}_as_gpio" for name in job.free_pins), "-d", part, "-o", f"{job.made}.fs", f"{job.made}{PLACED}"),
    )


def _freed_as_placed(job: _Job) -> tuple[str, ...]:
    """The GW5A alone keeps its own pins from the design as it is placed."""
    of_the_chip = [name for name in ("sspi", "i2c") if name in job.free_pins and job.chip["part"].startswith("GW5")]
    return tuple(word for name in of_the_chip for word in ("--vopt", f"{name}_as_gpio"))


def _ecp5_words(chip: dict[str, str]) -> tuple[str, ...]:
    return (f"--{chip['size']}", "--package", chip["package"], "--speed", chip["speed"])


def _ecp5(job: _Job):
    return ".bit", (
        job.yosys(f"synth_ecp5{job.design.top_option}"),
        (job.program("nextpnr-ecp5"), "-q", *chip_words("ecp5", job.chip), "--lpf", job.pins, "--json", f"{job.made}.json", "--textcfg", f"{job.made}.config",
         *job.placed),
        (job.program("ecppack"), "--compress", "--input", f"{job.made}.config", "--bit", f"{job.made}.bit"),
    )


def _gatemate_words(chip: dict[str, str]) -> tuple[str, ...]:
    return (f"--device={chip['device']}",)


def _gatemate(job: _Job):
    return ".bit", (
        job.yosys(f"synth_gatemate{job.design.top_option} -luttree -nomx8"),
        (job.program("nextpnr-himbaechel"), "-q", *chip_words("gatemate", job.chip), "--router", "router2", "--vopt", f"ccf={job.pins}",
         "--vopt", f"out={job.made}.txt", "--json", f"{job.made}.json", *job.placed),
        (job.program("gmpack"), f"{job.made}.txt", f"{job.made}.bit"),
    )


def _ice40_words(chip: dict[str, str]) -> tuple[str, ...]:
    return (f"--{chip['size']}", "--package", chip["package"])


def _ice40(job: _Job):
    size = job.chip["size"]
    dsp = " -device u -dsp" if size.startswith("u") else ""  # the UltraPlus alone has multipliers
    return ".bin", (
        job.yosys(f"synth_ice40{job.design.top_option}{dsp}"),
        (job.program("nextpnr-ice40"), "-q", *chip_words("ice40", job.chip), "--pcf", job.pins, "--json", f"{job.made}.json", "--asc", f"{job.made}.asc",
         *job.placed),
        (job.program("icepack"), f"{job.made}.asc", f"{job.made}.bin"),
    )


@dataclass(frozen=True)
class _Family:
    steps: Callable[[_Job], tuple[str, tuple]]
    chip: frozenset[str]  # what a board says of a chip
    chip_words: Callable[[dict[str, str]], tuple[str, ...]]  # as nextpnr takes it
    logic: str  # nextpnr's names for what a design uses most, and for the blocks of memory
    memory: str
    programs: tuple[str, ...]
    options: frozenset[str]  # of the synthesis, those a project may add: they choose how, and name no file
    loader: str = LOADER


def _options(names: str) -> frozenset[str]:
    return frozenset(f"-{name}" for name in names.split())


_FAMILIES = {
    "gowin": _Family(
        _gowin, frozenset({"synth", "device", "part"}), _gowin_words, "LUT4", "BSRAM", ("yosys", "nextpnr-himbaechel", "gowin_pack"),
        _options("noflatten retime nodffe nobram nolutram nowidelut noabc9 abc9 no-rw-check nodsp noalu noiopads strict-gw5a-dffs setundef"),
    ),
    "ecp5": _Family(
        _ecp5, frozenset({"size", "package", "speed"}), _ecp5_words, "TRELLIS_COMB", "DP16KD", ("yosys", "nextpnr-ecp5", "ecppack"),
        _options("noflatten dff retime nodffe nobram nolutram nowidelut noabc9 abc9 abc2 no-rw-check nodsp noccu2 asyncprld noiopad cmp2softlogic"),
    ),
    "gatemate": _Family(
        _gatemate, frozenset({"device"}), _gatemate_words, "CPE_LT", "RAM_HALF", ("yosys", "nextpnr-himbaechel", "gmpack"),
        _options("noflatten dff retime nobram noaddf nomult nomx8 nomx4 luttree noiopad noclkbuf abc_new"),
    ),
    "ice40": _Family(
        _ice40, frozenset({"size", "package"}), _ice40_words, "ICESTORM_LC", "ICESTORM_RAM", ("yosys", "nextpnr-ice40", "icepack"),
        _options("noflatten dff retime nocarry nodffe nobram spram dsp noabc no-rw-check"), loader=ICEPROG,
    ),
}


def programs(board: Board) -> tuple[str, ...]:
    family = _FAMILIES[board.family]
    return (*family.programs, family.loader)


def placer(family: str) -> str:
    """The program that places a design on a chip of this family: the second of its three, after the synthesis."""
    return _FAMILIES[family].programs[1]


def chip_words(family: str, chip: dict[str, str]) -> tuple[str, ...]:
    """What chooses the chip, as nextpnr takes it: a build and the whole chip's outline both need it, and nothing else of a design."""
    return _FAMILIES[family].chip_words(chip)


def folder_of(board: Board) -> str:
    return f"{FOLDER}/{board.name}"


def report_of(board: Board) -> str:
    return f"{folder_of(board)}/{REPORT}"


def steps(
    board: Board, chip: dict[str, str], design: Reading, pins: str, program: Callable[[str], str], read: Callable[[str], str] = lambda path: "",
    asked: Asked = Asked(),
) -> Plan:
    """`pins`: the project's file; the one a platform writes comes before it. `read`: the text of a file the steps before write."""
    folder, pins = folder_of(board), design.pins or pins
    job = _Job(design, asked.clock or board.clock, chip, pins, f"{folder}/{design.top}", report_of(board), program, free_pins=asked.free_pins or ())
    ending, made = _FAMILIES[board.family].steps(job)
    if design.options:
        made = _with_options(job, _FAMILIES[board.family], lambda: read(design.options), asked)
    return Plan(folder, job.made + ending, job.report, pins, design.then(made), design.options, job.made + PLACED)


def _with_options(job: _Job, family: _Family, said: Callable[[], str], asked: Asked) -> Iterator[tuple[str, ...]]:
    """`said` is asked when the first of these steps is, once the platform has written it."""
    words = said().split()
    taken = tuple(dict.fromkeys(word for word in words if word in family.options))
    clock = asked.clock or next((float(word[6:]) for word in words if _CLOCK.fullmatch(word)), job.clock)
    free = tuple(name for name in FREE_PINS if f"free={name}" in words) if asked.free_pins is None else asked.free_pins
    yield from family.steps(replace(job, options=taken, clock=clock, free_pins=free))[1]


def options_refused(board: Board, said: str) -> str:
    """What a platform adds to the synthesis and is not taken, to be read; "" for nothing. Any other word than those known could be a
    command of Yosys, which has one that runs programs."""
    words, refused = iter(said.split()), []
    for word in words:
        if word in _OURS:
            for _ in range(_OURS[word]):
                next(words, None)
        elif word not in _FAMILIES[board.family].options and not _CLOCK.fullmatch(word) and not word.startswith("free="):
            refused.append("".join(letter if letter.isprintable() else "?" for letter in word[:40]))
    more = [f"and {len(refused) - _MOST_SAID} more"] if len(refused) > _MOST_SAID else []
    return ", ".join(refused[:_MOST_SAID] + more)


def load_steps(board: Board, bitstream: str, flash: bool, program: Callable[[str], str]) -> tuple[str, ...]:
    """Into the chip's memory, lost at power off; or into its flash, which it starts from."""
    if _FAMILIES[board.family].loader == ICEPROG:
        return (program(ICEPROG), *([] if flash else ["-S"]), bitstream)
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


def report_text(report: str, family: str, before: str = "") -> str:
    """How full the chip is and how fast it could go, from nextpnr's report; `before`: that of the build before, to tell what changed."""
    try:
        said, names = json.loads(report), _FAMILIES[family]
        logic, memory, clocks = said["utilization"][names.logic], said["utilization"].get(names.memory), said["fmax"].values()
        slowest = min(clocks, key=_margin, default=None)
        was_used, was_fast = _before(before, names.logic)
        full = f"{_part_of(logic):.1f} % of the chip's logic"
        full += f" ({logic['used'] - was_used:+d})" if was_used not in (None, logic["used"]) else ""
        full += f" and {_part_of(memory):.0f} % of its memory used" if memory and memory["used"] else " used"
        was = f", {was_fast} before" if slowest is not None and was_fast not in ("", f"{slowest['achieved']:.0f}") else ""
        speed = "" if slowest is None else f"clock up to {slowest['achieved']:.0f} MHz ({slowest['constraint']:.0f} needed{was})"
    except (ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError):
        return ""
    return ", ".join(filter(None, [full, speed]))


def _before(report: str, logic: str) -> tuple[int | None, str]:
    """How much logic was used, and the clock's speed; None and "" when that is not known."""
    try:
        said = json.loads(report)
        slowest = min(said["fmax"].values(), key=_margin, default=None)
        return int(said["utilization"][logic]["used"]), "" if slowest is None else f"{slowest['achieved']:.0f}"
    except (ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError):
        return None, ""


def _margin(clock: dict) -> float:
    return clock["achieved"] / clock["constraint"]


def _part_of(use: dict) -> float:
    return 100 * use["used"] / use["available"]


# The files


def known_boards() -> list[Board]:
    """Those whose file can be read."""
    found = []
    for name in _files():
        try:
            found.append(read_board(name))
        except BoardError:
            continue  # said when a project names it
    return sorted(found, key=lambda board: board.title)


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
    return files_of("boards")


def _board(name: str, said: dict) -> Board:
    if set(said) - {"pins", "only_flash"} != _KEYS or type(said.get("only_flash", False)) is not bool:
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
    return Board(name, str(said["title"]), said["family"], said["loader"], said["clock"], said["usb"], chips, read_pins(said.get("pins", {})), said.get("only_flash", False))


def _either(names: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
