"""The microcontroller boards: a file of plain data for each (candide/boards/mcu, and the user's own in the same folder beside
settings.toml), and what each family of chips is loaded with. A project names a board, never a command. Pure, but for
reading the boards and the project."""

from __future__ import annotations

import contextlib
import pathlib
import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.trust import user_settings
from candide.plugins.firmware import Memory
from candide.plugins.fpga_boards import BoardError

FILE = "board.toml"
STM32, ESP32, RP2 = "stm32", "esp32", "rp2"  # the last: Raspberry Pi's RP2040 and RP2350
ZEPHYR = "zephyr"  # a board of Zephyr's own: west loads it, whatever its chip is
_BUNDLED = pathlib.Path(__file__).parent.parent / "boards" / "mcu"
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_USB = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")
_IDF = re.compile(r"^[^#\n]*include\s*\([^)\n]*/tools/cmake(?:v2)?/(?:project|idf)\.cmake", re.MULTILINE)
_IDF_TARGET = re.compile(r'^CONFIG_IDF_TARGET="(esp32\w*)"', re.MULTILINE)
OTHER_CHIP = "Candide: another chip answers, "  # what the loader prints, and its number
_COMMON = {"title", "family", "chip", "read_in"}
_LOADED_BY_USB = _COMMON | {"usb", "loader", "flash", "ram"}
_NO_USB = ("esp32", "esp32s2", "esp32c2")  # for a debugger: the ESP32-S2 has one for the programs only
_MAY_SAY = {"debug", "probe"}
_KEYS = {STM32: _LOADED_BY_USB | {"chip_id"}, ESP32: _COMMON, RP2: _LOADED_BY_USB}
_DFU_FLASH = re.compile(r'name="@Internal Flash\s*/(0x[0-9A-Fa-f]+)/([^"/]+)')
_DFU_SECTORS = re.compile(r"(\d+)\*(\d+)([ KM])")
_BY_JTAG = "interface/jlink.cfg"  # a probe that would speak JTAG unless told, for which many boards have no socket
_UNITS = {" ": 1, "K": 1024, "M": 1 << 20}
_PROJECT_KEYS = {"board", "chip", "probe", "program", "cross"}


@dataclass(frozen=True)
class ChipId:
    """The register (DBGMCU_IDCODE) by which a chip says which one it is, and what it says."""

    at: int
    says: int


@dataclass(frozen=True)
class Board:
    name: str
    title: str
    family: str
    chip: str
    usb: str = ""  # vendor:product, of what loads it
    loader: str = ""
    scripts: tuple[str, ...] = ()  # OpenOCD's own files for it
    flash: Memory = Memory(0, 0)
    ram: Memory = Memory(0, 0)
    chip_id: ChipId | None = None
    debug: tuple[str, ...] = ()  # OpenOCD's files to debug it with; none: it cannot be
    probe: str = ""  # what that needs between the computer and the board, when it is not on it


@dataclass(frozen=True)
class Project:
    board: str = ""
    program: str = ""  # the target to load, when there are several
    cross: str = ""  # the cross file the first build folder is set up with
    chip: str = ""  # in place of a board, of one's own
    probe: str = ""  # what loads that chip


# What loads a chip


def openocd_argv(program: str, scripts: Iterable[str], steps: Iterable[str], gdb: str = "disabled") -> list[str]:
    """Without the ports it opens unless told: whoever is on this computer could then have it run commands."""
    commands = (f"gdb_port {gdb}", "telnet_port disabled", "tcl_port disabled", *steps)
    by_wires = [part for script in scripts for part in ("-f", script, *(["-c", "transport select swd"] if script == _BY_JTAG else []))]
    return [program, *by_wires, *(part for command in commands for part in ("-c", command))]


def _openocd(board: Board, program: str, image: str) -> list[str]:
    return openocd_argv(program, board.scripts, [*_same_chip(board), f"program {{{image}}} verify reset exit"])


def write_argv(board: Board, openocd: str, image: str) -> list[str]:
    """Writes the program by what debugs the board, which may not be what loads it."""
    _check_plain(image)
    return openocd_argv(openocd, board.debug, [*probe_speed(board), *_same_chip(board), f"program {{{image}}} verify reset exit"])


def probe_speed(board: Board) -> list[str]:
    return ["adapter speed 5000"] if board.family == RP2 else []  # in kHz; the Debug Probe has none of its own


def _same_chip(board: Board) -> list[str]:
    """OpenOCD stops here, before it writes, when another chip answers: a program that sets the power supply of the wrong one can
    lock it. The one there goes on with its own program."""
    if board.chip_id is None:
        return []
    ask = f"set chip [expr {{[lindex [read_memory {board.chip_id.at:#x} 32 1] 0] & 0xfff}}]"
    wrong = f'if {{$chip != {board.chip_id.says:#x}}} {{echo [format "{OTHER_CHIP}0x%x" $chip]; reset run; shutdown error}}'
    return ["init", "reset halt", ask, wrong]


def _dfu_util(board: Board, program: str, image: str) -> list[str]:
    """The chip's own loader, by its USB port. `leave`: it then starts the program."""
    return [program, "-d", board.usb, "-a", "0", "-s", f"{board.flash.start:#010x}:leave", "-D", image]


def _picotool(_board: Board, program: str, image: str) -> list[str]:
    """-f: a board that runs a program of the SDK is asked to wait for another; -v and -x: check it, start it."""
    return [program, "load", "-f", "-v", "-x", image]


@dataclass(frozen=True)
class Loader:
    argv: Callable[[Board, str, str], list[str]]
    title: str
    reads_elf: bool
    first: str = ""  # what the user does before


LOADERS = {
    "openocd": Loader(_openocd, "OpenOCD", True),
    "dfu-util": Loader(_dfu_util, "dfu-util", False, "hold BOOT0, press and release NRST, let BOOT0 go, and load again"),
    "picotool": Loader(_picotool, "picotool", True, "hold BOOTSEL while you plug the board in, and load again"),
}


def load_argv(board: Board, program: str, image: str) -> list[str]:
    """`image`: from the project's folder. OpenOCD reads its command as Tcl: only plain names go in."""
    _check_plain(image)
    return LOADERS[board.loader].argv(board, program, image)


def _check_plain(image: str) -> None:
    if not re.fullmatch(r"[\w./ +-]+", image) or image.startswith("-"):
        raise BoardError(f"{image}: a program to load has letters, digits, spaces and . _ + - in its path")


# Which chip is there


def other_chip(lines: Iterable[str]) -> str:
    """The chip OpenOCD found in place of the board's, by the boards Candide knows; "" when it was the right one."""
    said = next((line.partition(OTHER_CHIP)[2].strip() for line in lines if OTHER_CHIP in line), "")
    if not said:
        return ""
    known = {f"{board.chip_id.says:#x}": board.chip for board in map(read_board, _readable()) if board.chip_id}
    return f"an {known[said]} or one of its kind" if said in known else f"another kind ({said})"


def dfu_flash(lines: Iterable[str], board: Board) -> int | None:
    """The bytes of flash of the chip dfu-util lists, by the sectors it has: "@Internal Flash  /0x08000000/04*016Kg,01*064Kg".
    None when none answers. https://dfu-util.sourceforge.net/dfuse.html"""
    said = next((found for line in lines if board.usb in line and (found := _DFU_FLASH.search(line))), None)
    if said is None or int(said.group(1), 16) != board.flash.start:
        return None
    return sum(int(count) * int(size) * _UNITS[unit] for count, size, unit in _DFU_SECTORS.findall(said.group(2)))


# The files


def names() -> list[str]:
    return sorted(_files())


def read_board(name: str) -> Board:
    files = _files()
    if name not in files:
        raise BoardError(f"no board named {name}; there are {', '.join(sorted(files))}")
    try:
        return _board(name, tomllib.loads(files[name].read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise BoardError(f"{files[name].name}: {error}") from error


def _readable() -> list[str]:
    """Without those of the user that do not read: said when they are used."""
    found = []
    for name in names():
        with contextlib.suppress(BoardError):
            read_board(name)
            found.append(name)
    return found


def _files() -> dict[str, pathlib.Path]:
    """By name; the user's own take the place of Candide's."""
    return {path.stem: path for folder in (_BUNDLED, user_settings() / "boards" / "mcu") for path in sorted(folder.glob("*.toml"))}


def _board(name: str, said: dict) -> Board:
    family = said.get("family")
    if family not in _KEYS:
        raise ValueError(f"family is {' or '.join(_KEYS)}")
    keys, more = _KEYS[family], {"scripts"} if said.get("loader") == "openocd" else set()
    if set(said) - {"read_in"} - _MAY_SAY != (keys | more) - {"read_in"}:
        raise ValueError(f"a board of this family has {', '.join(sorted(keys | more))}")
    if wrong := [word for word in (name, said["chip"], *said.get("scripts", []), *said.get("debug", [])) if not _is_word(word)]:
        raise ValueError(f"{wrong[0]!r} is not a plain word")
    debug, probe = tuple(said.get("debug", said.get("scripts", []))), str(said.get("probe", ""))
    if family == ESP32:
        return Board(name, str(said["title"]), family, said["chip"], debug=debug or _esp_debug(said["chip"]), probe=probe)
    if said["loader"] not in LOADERS:
        raise ValueError(f"loader is {' or '.join(LOADERS)}")
    if not _USB.fullmatch(str(said["usb"])):
        raise ValueError('usb is as "0483:374b"')
    flash, ram = _memory(said["flash"]), _memory(said["ram"])
    chip_id = _chip_id(said["chip_id"]) if "chip_id" in said else None
    return Board(name, str(said["title"]), family, said["chip"], said["usb"], said["loader"], tuple(said.get("scripts", [])), flash, ram, chip_id, debug, probe)


def _esp_debug(chip: str) -> tuple[str, ...]:
    """Espressif's OpenOCD has a file for each chip that is debugged through its own USB; the others need a probe."""
    return () if chip in _NO_USB else (f"board/{chip}-builtin.cfg",)


def _chip_id(said) -> ChipId:
    match said:
        case {"at": int(at), "says": int(says)} if at >= 0 and 0 < says <= 0xFFF and len(said) == 2:
            return ChipId(at, says)
    raise ValueError("chip_id is as { at = 0xE0042000, says = 0x421 }")


def _is_word(said) -> bool:
    return isinstance(said, str) and _WORD.fullmatch(said) is not None and ".." not in said


def _memory(said) -> Memory:
    match said:
        case {"start": int(start), "size": int(size)} if start >= 0 and size > 0 and len(said) == 2:
            return Memory(start, size)
    raise ValueError("a memory is as { start = 0x08000000, size = 524288 }")


# The project


def read_project(text: str) -> Project:
    try:
        said = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise BoardError(f"{FILE}: {error}") from error
    if ("board" in said) == ("chip" in said) or not set(said) <= _PROJECT_KEYS or not all(_is_word(value) for value in said.values()):
        raise BoardError(f'{FILE} has board = "..." or chip = "..." and, if need be, program and cross')
    if "probe" in said and "board" in said:
        raise BoardError(f"{FILE}: a board says itself what loads it; probe goes with chip")
    return Project(**said)


def is_idf(cmake: str) -> bool:
    """Whether a CMakeLists.txt is an ESP-IDF project's."""
    return _IDF.search(cmake) is not None


def idf_target(*configurations: str) -> str:
    """The chip the first of these sdkconfig files names; ESP-IDF's own usual one without."""
    return next((found.group(1) for text in configurations if (found := _IDF_TARGET.search(text))), "esp32")


def esp_chip(chip: str) -> Board:
    """An ESP-IDF project says its chip, and not on which board it is."""
    family, version = chip[:5], chip[5:]
    return Board("", "-".join(filter(None, [family.upper(), version.upper()])), ESP32, chip, debug=_esp_debug(chip))
