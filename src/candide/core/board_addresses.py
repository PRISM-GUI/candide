"""The addresses a board writes on its serial port as it crashes, in words: "Backtrace: 0x400d1234:0x3ffb0" is followed by a line for each that is
of the program's code, with its function and its place, as `idf.py monitor` does."""

from __future__ import annotations

import pathlib
import re
import struct
import subprocess
from collections.abc import Callable, Iterable

from candide.core import programs

_ADDRESS = re.compile(r"\b(?:0x)?([0-9a-fA-F]{8})\b")
_COMPILER = re.compile(r"(gcc|g\+\+|cc|c\+\+|clang|clang\+\+)(-[\d.]+)?(\.exe)?$")
_HEADER = struct.Struct("<4sBB10xHHIIIII6H")  # of an ELF file, for 32 bits
_SEGMENT = struct.Struct("<8I")
_LOADED, _RUNS = 1, 1
_MOST_AT_ONCE = 64  # addresses of one group of lines
_SECONDS = 10.0
_NOWHERE = "??"


class BoardAddresses:
    """`program`: the one the board has, and the compilers of its build; none while they are not known, or not to be run."""

    def __init__(self, root: pathlib.Path, program: Callable[[], tuple[pathlib.Path, Iterable[str]] | None]):
        self._root, self._program = root, program
        self._known: dict[int, list[str]] = {}
        self._read: tuple[pathlib.Path, int] | None = None  # the program they are of, and when it was built

    def __call__(self, lines: list[str]) -> list[str]:
        """The lines, each followed by what its addresses are. On the thread that reads the port."""
        named = [[int(word, 16) for word in _ADDRESS.findall(line)] for line in lines]
        if not any(named):
            return lines
        try:
            self._look_up(list(dict.fromkeys(address for each in named for address in each))[:_MOST_AT_ONCE])
        except (OSError, ValueError, RuntimeError, struct.error, subprocess.SubprocessError):
            return lines  # what the board wrote matters more than what it means
        return [said for line, addresses in zip(lines, named) for said in (line, *(place for address in addresses for place in self._known.get(address, ())))]

    def _look_up(self, addresses: list[int]) -> None:
        if (there := self._program()) is None:
            return
        file, compilers = there
        built = (file, file.stat().st_mtime_ns)
        if built != self._read:
            self._known, self._read = {}, built
        places = code_places(file)
        asked = [address for address in addresses if address not in self._known and any(first <= address < last for first, last in places)]
        if asked and (tool := _addr2line(compilers, self._root)):
            said = subprocess.run(
                [tool, "-a", "-f", "-i", "-C", "-e", str(file), *map(hex, asked)], capture_output=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL, cwd=pathlib.Path.home(), timeout=_SECONDS, check=True,
            ).stdout
            self._known |= dict(zip(asked, told(said, self._root), strict=True))


def code_places(program: pathlib.Path) -> list[tuple[int, int]]:
    """Where the code of a 32-bit program is in the chip: first and last addresses."""
    with open(program, "rb") as file:
        magic, bits, order, _type, _machine, _version, _entry, table, _sections, _flags, _header, size, count, *_ = _HEADER.unpack(file.read(_HEADER.size))
        if (magic, bits, order) != (b"\x7fELF", 1, 1):
            return []
        file.seek(table)
        rows = [_SEGMENT.unpack_from(file.read(size)) for _ in range(count)]
    return [(address, address + length) for kind, _offset, address, _kept, _stored, length, flags, _align in rows if kind == _LOADED and flags & _RUNS]


def _addr2line(compilers: Iterable[str], root: pathlib.Path) -> str | None:
    """The one beside the compiler: that of this computer knows neither the ESP32 nor the names of an ARM."""
    beside = (_COMPILER.sub(lambda name: ("llvm-" if "clang" in name[1] else "") + "addr2line" + (name[3] or ""), path) for path in compilers)
    return next((path for path in beside if pathlib.PurePath(path).name.find("addr2line") >= 0 and pathlib.Path(path).is_file()), None) or programs.find(
        "addr2line", outside=[root]
    )


def told(said: str, root: pathlib.Path) -> list[list[str]]:
    """What `addr2line -a -f -i` answers, for each address: the line of the innermost function, then of those it was put into."""
    found: list[list[str]] = []
    lines = iter(said.splitlines())
    for line in lines:
        if line.startswith("0x"):
            address, function = line, next(lines, _NOWHERE)
            found.append(_line(address, "", function, next(lines, _NOWHERE), root))
        elif found:
            found[-1] += _line(address, "inlined in ", line, next(lines, _NOWHERE), root)
    return found


def _line(address: str, how: str, function: str, place: str, root: pathlib.Path) -> list[str]:
    if function == _NOWHERE:
        return []
    path, _, number = place.partition(" (")[0].rpartition(":")
    known = path not in ("", _NOWHERE) and number.isdecimal() and number != "0"
    own = pathlib.PurePath(path).relative_to(root).as_posix() if pathlib.PurePath(path).is_relative_to(root) else path
    return [f"  {address}  {how}{function}" + (f"  {own}:{number}" if known else "")]
