"""What fills a program: its sections, and in each one the functions and the variables, as a profile whose amounts are bytes. Of an ELF file,
as programs are on Linux and for microcontrollers. Pure, but for reading the file."""

from __future__ import annotations

import os
import pathlib
import re
import struct
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from candide.core import profiles
from candide.core.profiles import Function, Profile

_START = struct.Struct("<4sBB10x")
# By the number of bits: the header and a section's, https://refspecs.linuxfoundation.org/elf/gabi4+/ch4.sheader.html
_HEADERS = {1: (struct.Struct("<HHIIIIIHHHHHH"), struct.Struct("<10I")), 2: (struct.Struct("<HHIQQQIHHHHHH"), struct.Struct("<IIQQQQIIQQ"))}
_ONLY_ADDRESSES = (b"_dummy", b".dummy")  # of the ESP32: they hold nothing, and keep the next one from being there
_ZEROS = 8  # SHT_NOBITS
_WRITTEN, _LOADED, _RUNS, _OF_A_THREAD = 1, 2, 4, 0x400
_SYMBOL = re.compile(r"(\d+) (\d+) \w (.+)", re.ASCII)  # address, bytes, name
_LONGEST_NAME = 300
_MOST_NAMES = 1 << 20  # bytes of the names of sections
_MOST_NAMED = 5_000  # each a box: the smaller ones are one together
_LEAST_LEFT = 16  # bytes of a section without a name: less is what aligns the rest
LIBRARIES = "Libraries"


class NoMap(ValueError):
    """The message says why."""


@dataclass(frozen=True)
class Section:
    name: str
    address: int
    size: int
    kind: str  # Code, Constants, Variables, Variables at zero

    def holds(self, address: int) -> bool:
        return self.address <= address < self.address + self.size


@dataclass(frozen=True)
class Symbol:
    address: int
    size: int
    name: str


def sections(program: pathlib.Path) -> list[Section]:
    """Those the program has in memory when it runs."""
    try:
        with open(program, "rb") as file:
            magic, bits, order = _START.unpack(file.read(_START.size))
            if magic != b"\x7fELF" or bits not in _HEADERS or order != 1:
                raise NoMap(f"{program.name} is not an ELF program: only those are read")
            header, entry = _HEADERS[bits]
            *_, table, _flags, _size, _segment, _segments, step, count, names = header.unpack(file.read(header.size))
            file.seek(table)
            rows = [entry.unpack_from(file.read(step)) for _ in range(count)]
            file.seek(rows[names][4])
            text = file.read(min(rows[names][5], _MOST_NAMES))
        return _loaded(rows, text)
    except NoMap:
        raise
    except (OSError, struct.error, IndexError, ValueError, OverflowError) as error:
        raise NoMap(f"{program.name} cannot be read: {error}") from error


def _loaded(rows: list[tuple], text: bytes) -> list[Section]:
    return [
        Section(text[name : text.index(b"\0", name)].decode("utf-8", "replace"), address, size, _kind(type, flags))
        for name, type, flags, address, _offset, size, *_ in rows
        if flags & _LOADED and size and not text[name:].split(b"\0", 1)[0].endswith(_ONLY_ADDRESSES) and not (type == _ZEROS and flags & _OF_A_THREAD)  # which has no place of its own
    ]


def _kind(type: int, flags: int) -> str:
    if type == _ZEROS:
        return "Variables at zero"
    if flags & _RUNS:
        return "Code"
    return "Variables" if flags & _WRITTEN else "Constants"


def symbols(lines: Iterable[str]) -> list[Symbol]:
    """What `nm --print-size --radix=d --demangle` lists, the largest first; two names of one address count once."""
    found: dict[int, Symbol] = {}
    for match in filter(None, map(_SYMBOL.fullmatch, lines)):
        if int(match[2]):
            found.setdefault(int(match[1]), Symbol(int(match[1]), int(match[2]), match[3][:_LONGEST_NAME]))
    return sorted(found.values(), key=lambda symbol: (-symbol.size, symbol.name))


def program_map(title: str, parts: Iterable[Section], named: Iterable[Symbol], places: Mapping[int, str], root: pathlib.Path, note: str = "") -> Profile:
    """`places`: by address, the `path:line` of a function. Its name leads to it even so."""
    parts, weights = list(parts), defaultdict(float)
    left = {part: part.size for part in parts}
    for number, symbol in enumerate(named):
        part = next((part for part in parts if part.holds(symbol.address)), None)
        if part is None:
            continue
        size = min(symbol.size, left[part])
        left[part] -= size
        if size and number < _MOST_NAMED:
            weights[_first(part), *_of_file(places.get(symbol.address, ""), root), _function(symbol, places)] += size
        elif size:
            weights[_first(part), Function(f"smaller ones in {part.name}")] += size
    for part, size in left.items():
        if size >= _LEAST_LEFT:
            weights[_first(part), Function(f"without a name in {part.name}")] += size
    return profiles.of_weights(dict(weights), title, "bytes", note)


def _first(part: Section) -> Function:
    return Function(f"{part.name}: {part.kind.lower()}", is_thread=True)


def _function(symbol: Symbol, places: Mapping[int, str]) -> Function:
    path, _, line = places.get(symbol.address, "").rpartition(":")
    return Function(symbol.name, path, int(line)) if path else Function(symbol.name)


def _of_file(place: str, root: pathlib.Path) -> tuple[Function, ...]:
    """The folder and the file; those outside the project in one box."""
    path = pathlib.PurePath(place.rpartition(":")[0])
    if not path.name:
        return ()
    if not path.is_relative_to(root):
        return (Function(LIBRARIES),)
    inside = path.relative_to(root)
    folder = inside.parent.as_posix()
    return (*([Function(f"{folder}/")] if folder != "." else []), Function(inside.as_posix(), str(path), 1))


def said_places(answers: Iterable[str]) -> list[str]:
    """`path:line` for each line `addr2line` answers, "" where it knows none."""
    said = []
    for answer in answers:
        path, _, line = answer.partition(" (")[0].rpartition(":")
        said.append(f"{os.path.normpath(path)}:{line}" if path and path != "??" and line.isdecimal() and int(line) else "")
    return said
