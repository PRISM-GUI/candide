"""What a microcontroller's program is made of, read from the files its build left: where it goes in the chip, how full it
makes it, and the bytes of the flash. Pure."""

from __future__ import annotations

import json
import struct
from collections.abc import Iterable
from dataclasses import dataclass

ARM = 40  # ELF's number for the processor
_HEADER = struct.Struct("<4sBB10xHHIIIII6H")  # https://refspecs.linuxfoundation.org/elf/gabi4+/ch4.eheader.html
_SEGMENT = struct.Struct("<8I")
_LOADED = 1  # PT_LOAD
_MOST_BYTES = 64 << 20  # of a flash image: a wrong address must not fill the memory
_PARTITION = struct.Struct("<HBBII16sI")  # https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/partition-tables.html
_PARTITION_MAGIC, _APP = 0x50AA, 0
_ESP_RAM = ("DIRAM", "DRAM")  # esp-idf-size's names for the memory variables go to


class FirmwareError(ValueError):
    """The program cannot go into the board; the message says why."""


@dataclass(frozen=True)
class Memory:
    start: int
    size: int

    def holds(self, address: int, size: int = 0) -> bool:
        return self.start <= address and address + size <= self.start + self.size


@dataclass(frozen=True)
class Segment:
    address: int  # where the program finds it
    kept: int  # where it is in the flash
    data: bytes
    size: int  # in memory: what follows the data is zeros


def segments(program: bytes) -> list[Segment]:
    """Those of an ELF file for a 32-bit ARM."""
    try:
        magic, bits, order, _type, machine, _version, _entry, table, _sections, _flags, _header, entry_size, count, *_ = _HEADER.unpack_from(program)
        if (magic, bits, order, machine) != (b"\x7fELF", 1, 1, ARM):
            raise FirmwareError("it is not a program for an ARM microcontroller")
        read = [_SEGMENT.unpack_from(program, table + index * entry_size) for index in range(count)]
    except struct.error as error:
        raise FirmwareError("its file is cut short") from error
    return [
        Segment(address, kept, program[offset:offset + stored], size)
        for kind, offset, address, kept, stored, size, _flags, _align in read
        if kind == _LOADED and size
    ]


def flash_image(found: Iterable[Segment], flash: Memory) -> bytes:
    """The flash from its start, as a loader that knows no ELF takes it."""
    stored = [segment for segment in found if segment.data]
    check_goes_in(stored, flash)
    image = bytearray(b"\xff" * min(_MOST_BYTES, max(segment.kept + len(segment.data) - flash.start for segment in stored)))
    for segment in stored:
        at = segment.kept - flash.start
        image[at:at + len(segment.data)] = segment.data
    return bytes(image)


def check_goes_in(found: Iterable[Segment], flash: Memory) -> None:
    stored = [segment for segment in found if segment.data]
    if not stored:
        raise FirmwareError("it has nothing to write to the flash")
    for segment in stored:
        if not flash.holds(segment.kept, len(segment.data)):
            raise FirmwareError(f"part of it goes at {segment.kept:#x}, and the chip's flash is {flash.size // 1024} KB from {flash.start:#x}")


def usage(found: Iterable[Segment], flash: Memory, ram: Memory) -> str:
    # simplify: `ram` is the chip's main memory; what a program puts in its others is not counted. Upgrade: several in the board's file.
    parts = list(found)
    kept = sum(len(segment.data) for segment in parts if flash.holds(segment.kept))
    used = sum(segment.size for segment in parts if ram.holds(segment.address))
    return f"{100 * kept / flash.size:.1f} % of the flash used" + (f", {100 * used / ram.size:.1f} % of the RAM" if ram.size else "")


def esp_partition(table: bytes) -> int:
    """The bytes a program may have: its smallest partition of ESP-IDF's table; 0 without one."""
    whole = table[: len(table) - len(table) % _PARTITION.size]
    rows = [row for row in _PARTITION.iter_unpack(whole) if row[0] == _PARTITION_MAGIC]
    return min((size for _magic, kind, _subtype, _offset, size, _label, _flags in rows if kind == _APP), default=0)


def esp_ram(report: str) -> float | None:
    """The part of the RAM in use, from `esp_idf_size --format json2`."""
    try:
        layout = {part["name"]: part for part in json.loads(report)["layout"]}
        memory = next(layout[name] for name in _ESP_RAM if name in layout)
        return memory["used"] / memory["total"]
    except (ValueError, KeyError, TypeError, StopIteration, ZeroDivisionError):
        return None


def esp_usage(program_size: int, partition: int, ram: float | None) -> str:
    flash = f"{100 * program_size / partition:.1f} % of its place in the flash used" if program_size and partition else ""
    return ", ".join(filter(None, [flash, "" if ram is None else f"{100 * ram:.1f} % of the RAM"]))
