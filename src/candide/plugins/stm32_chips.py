"""A board known only by its STM32: one's own, or that of a project STM32CubeMX or STM32CubeIDE made. What the chip's name says is enough to load and debug it
through a probe. Pure."""

from __future__ import annotations

import re
from collections.abc import Iterable

from candide.plugins.firmware import Memory
from candide.plugins.fpga_boards import BoardError
from candide.plugins.mcu_boards import STM32, Board, ChipId, read_board

_NAME = re.compile(r"STM32(WBA|[A-Z][A-Z0-9])([0-9A-Z]{2})([A-Z])([0-9A-Z])[0-9A-Zx]*", re.ASCII)  # family, line, pins, flash
_LINE = re.compile(r"STM32(WBA|[A-Z][A-Z0-9])([0-9A-Z]{2})", re.ASCII)  # without the letters of its pins and flash
_FLASH = {"4": 16, "6": 32, "8": 64, "B": 128, "Z": 192, "C": 256, "D": 384, "E": 512, "F": 768, "G": 1024, "H": 1536, "I": 2048, "J": 4096}  # KB
_FLASH_START = 0x08000000
# OpenOCD's file for each family (0.12), where it is not "stm32" + family + "x.cfg".
_TARGETS = {family: f"stm32{family.lower()}x.cfg" for family in ("C0", "F0", "F1", "F2", "F3", "F4", "F7", "G0", "G4", "H7", "L4", "L5", "U0", "U5", "WB", "WL")}
_TARGETS |= {"L0": "stm32l0.cfg", "L1": "stm32l1.cfg"}
_TWO_BANKS = {"H7": "stm32h7x_dual_bank.cfg"}  # of 2 MB: the second is not seen by the usual file
# Each kind of H7 is fed in another way, and the program of one can lock another: which one answers is asked first.
_H7_LINES = {0x450: ("42", "43", "45", "47", "50", "53", "55", "57"), 0x480: ("A3", "B0", "B3"), 0x483: ("23", "25", "30", "33", "35")}
_H7_SAYS_AT = 0x5C001000
# By OpenOCD's name, with the USB number of its maker when it has one.
PROBES = {"stlink": ("an ST-LINK", "0483"), "jlink": ("a J-Link", "1366"), "cmsis-dap": ("a CMSIS-DAP probe", "")}
ST_LINKS = ("0483:3748", "0483:374b", "0483:374d", "0483:374e", "0483:374f", "0483:3752", "0483:3753", "0483:3754")
_IOC = re.compile(r"^(board|Mcu\.CPN|Mcu\.UserName|Mcu\.Name)=(\S+)$", re.MULTILINE)
_REGION = re.compile(r"^\s*(\w+)\s*(?:\([^)]*\))?\s*:\s*ORIGIN\s*=\s*(0x[0-9a-fA-F]+)\s*,\s*LENGTH\s*=\s*(0x[0-9a-fA-F]+|\d+)\s*([KM]?)", re.MULTILINE)
_RAM = range(0x20000000, 0x40000000)
_FLASHES = range(_FLASH_START, 0x08200000)
_NONE = Memory(0, 0)
_UNITS = {"": 1, "K": 1024, "M": 1 << 20}


def chip_board(chip: str, probe: str = "", ram: Memory = _NONE, flash: Memory = _NONE) -> Board:
    """`probe`: of PROBES, an ST-LINK without. `ram`, `flash`: as the project's linker script has them; the flash is needed for a chip whose name
    does not say it, as STM32F429."""
    probe = probe or "stlink"
    if probe not in PROBES:
        raise BoardError(f"probe is {' or '.join(PROBES)}")
    said = _NAME.fullmatch(chip) or _LINE.fullmatch(chip)
    if says_its_flash(chip):
        flash = Memory(_FLASH_START, _FLASH[said[4]] << 10)
    if said is None or not flash.size:
        raise BoardError(f"{chip}: the name of a chip is whole, as STM32F446RE")
    family, line = said[1], said[2]
    if family not in _TARGETS:
        raise BoardError(f"the {chip}: Candide does not know how OpenOCD loads the STM32{family}")
    target = _TWO_BANKS.get(family, _TARGETS[family]) if flash.size > 1 << 20 else _TARGETS[family]
    says = next((number for number, lines in _H7_LINES.items() if line in lines), None) if family == "H7" else None
    if family == "H7" and says is None:
        raise BoardError(f"the {chip}: Candide does not know this kind of H7, and the program of another can lock it")
    title, usb = PROBES[probe]
    return Board(
        "", chip, STM32, chip, usb, "openocd", (f"interface/{probe}.cfg", f"target/{target}"), flash, ram,
        None if says is None else ChipId(_H7_SAYS_AT, says), debug=(f"interface/{probe}.cfg", f"target/{target}"), probe=title,
    )


def cube_board(text: str, known: Iterable[str], ram: Memory = _NONE) -> Board | None:
    """Of STM32CubeMX's .ioc file: the board it names when it is one of `known`, else its chip; None when it says neither."""
    said = dict(_IOC.findall(text))
    names = {_plain(name): name for name in known}
    if (name := names.get(_plain(said.get("board", "")))) is not None:
        return read_board(name)
    chip = next((said[key] for key in ("Mcu.CPN", "Mcu.UserName", "Mcu.Name") if _NAME.fullmatch(said.get(key, "")) and "(" not in said[key]), None)
    return None if chip is None else chip_board(short_name(chip), ram=ram)


def chip_of_scripts(paths: Iterable[str]) -> str:
    """The one chip the linker scripts are for, by ST's way to name them, STM32F746NGHx_FLASH.ld, or stm32f429.ld, where the
    chip is named by its line only; "" for none or several."""
    named = {short_name(re.split(r"[_.]", path.rpartition("/")[2])[0].upper()) for path in paths if path.lower().endswith(".ld")}
    whole = [name for name in named if (said := _NAME.fullmatch(name)) and said[4] in _FLASH and said[1] in _TARGETS]
    lines = [name for name in named if (said := _LINE.fullmatch(name)) and said[1] in _TARGETS]
    found = whole or lines
    return found[0] if len(found) == 1 else ""


def says_its_flash(chip: str) -> bool:
    return (said := _NAME.fullmatch(chip)) is not None and said[4] in _FLASH


def short_name(chip: str) -> str:
    """Up to its flash: "STM32F746NG" for the STM32F746NGHx or the STM32F746NGH6, which differ by their package."""
    found = re.match(r"STM32(?:WBA|[A-Z][A-Z0-9])[0-9A-Z]{2}[A-Z][0-9A-Z]", chip)
    return found[0] if found else chip


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def linker_ram(script: str) -> Memory:
    """The largest memory for variables a linker script has, or none."""
    return _largest(script, _RAM)


def linker_flash(script: str) -> Memory:
    return _largest(script, _FLASHES)


def _largest(script: str, places: range) -> Memory:
    found = [Memory(int(start, 16), int(size, 0) * _UNITS[unit]) for _name, start, size, unit in _REGION.findall(script)]
    return max((memory for memory in found if memory.start in places and memory.size), key=lambda memory: memory.size, default=_NONE)
