"""The microcontroller boards: a file of plain data for each (candide/boards/mcu, and the user's own in the same folder beside
settings.toml), and what each family of chips is loaded with. A project names a board, never a command. Pure, but for
reading the boards and the project."""

from __future__ import annotations

import pathlib
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.trust import user_settings
from candide.plugins.firmware import Memory
from candide.plugins.fpga_boards import BoardError

FILE = "board.toml"
STM32, ESP32, RP2 = "stm32", "esp32", "rp2"  # the last: Raspberry Pi's RP2040 and RP2350
_BUNDLED = pathlib.Path(__file__).parent.parent / "boards" / "mcu"
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
_USB = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")
_IDF = re.compile(r"^[^#\n]*include\s*\([^)\n]*/tools/cmake(?:v2)?/(?:project|idf)\.cmake", re.MULTILINE)
_IDF_TARGET = re.compile(r'^CONFIG_IDF_TARGET="(esp32\w*)"', re.MULTILINE)
_COMMON = {"title", "family", "chip", "read_in"}
_LOADED_BY_USB = _COMMON | {"usb", "loader", "flash", "ram"}
_KEYS = {STM32: _LOADED_BY_USB, ESP32: _COMMON, RP2: _LOADED_BY_USB}
_PROJECT_KEYS = {"board", "program", "cross"}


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


@dataclass(frozen=True)
class Project:
    board: str
    program: str = ""  # the target to load, when there are several
    cross: str = ""  # the cross file the first build folder is set up with


# What loads a chip


def _openocd(board: Board, program: str, image: str) -> list[str]:
    scripts = [part for script in board.scripts for part in ("-f", script)]
    return [program, *scripts, "-c", f"program {{{image}}} verify reset exit"]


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
    if not re.fullmatch(r"[\w./ +-]+", image) or image.startswith("-"):
        raise BoardError(f"{image}: a program to load has letters, digits, spaces and . _ + - in its path")
    return LOADERS[board.loader].argv(board, program, image)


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


def _files() -> dict[str, pathlib.Path]:
    """By name; the user's own take the place of Candide's."""
    return {path.stem: path for folder in (_BUNDLED, user_settings() / "boards" / "mcu") for path in sorted(folder.glob("*.toml"))}


def _board(name: str, said: dict) -> Board:
    family = said.get("family")
    if family not in _KEYS:
        raise ValueError(f"family is {' or '.join(_KEYS)}")
    keys, more = _KEYS[family], {"scripts"} if said.get("loader") == "openocd" else set()
    if set(said) - {"read_in"} != (keys | more) - {"read_in"}:
        raise ValueError(f"a board of this family has {', '.join(sorted(keys | more))}")
    if wrong := [word for word in (name, said["chip"], *said.get("scripts", [])) if not _is_word(word)]:
        raise ValueError(f"{wrong[0]!r} is not a plain word")
    if family == ESP32:
        return Board(name, str(said["title"]), family, said["chip"])
    if said["loader"] not in LOADERS:
        raise ValueError(f"loader is {' or '.join(LOADERS)}")
    if not _USB.fullmatch(str(said["usb"])):
        raise ValueError('usb is as "0483:374b"')
    flash, ram = _memory(said["flash"]), _memory(said["ram"])
    return Board(name, str(said["title"]), family, said["chip"], said["usb"], said["loader"], tuple(said.get("scripts", [])), flash, ram)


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
    if not said.get("board") or not set(said) <= _PROJECT_KEYS or not all(_is_word(value) for value in said.values()):
        raise BoardError(f'{FILE} has board = "..." and, if need be, program and cross')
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
    return Board("", "-".join(filter(None, [family.upper(), version.upper()])), ESP32, chip)
