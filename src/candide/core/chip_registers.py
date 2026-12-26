"""The registers of a microcontroller, by the SVD file its maker publishes (CMSIS-SVD): peripherals, their registers and the fields of
those. Pure. The file is untrusted: no document type, so no entity, and a limit to what it may unfold into.

https://open-cmsis-pack.github.io/svd-spec/main/svd_Format_pg.html"""

from __future__ import annotations

import itertools
import pathlib
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

MOST_BYTES = 16_000_000
_MOST_REGISTERS = 2000  # of a peripheral
_MOST_FIELDS = 64  # of a register: one a bit
_MOST_DEEP = 8  # clusters in clusters
_MOST_TEXT = 90
_LAST_ADDRESS = 2**64
_BIT_RANGE = re.compile(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]")
_INDEXES = re.compile(r"(\d+)-(\d+)")


class RegistersError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    name: str
    text: str
    low: int
    width: int
    meanings: tuple[tuple[int, str], ...] = ()

    def said(self, register: int) -> str:
        """Its value in that of its register, with the name the file gives it, else what the field is."""
        value = register >> self.low & (1 << self.width) - 1
        meaning = dict(self.meanings).get(value, "")
        return "  ".join(filter(None, [f"{value:#x}" if value > 9 else str(value), meaning or self.text]))


@dataclass(frozen=True)
class Register:
    name: str
    address: int
    size: int  # in bytes
    fields: tuple[Field, ...]
    unread: str = ""  # why it is not read

    def said(self, value: int) -> str:
        return f"0x{value:0{2 * self.size}x}"


@dataclass(frozen=True)
class _Usual:
    """What a register has of what holds it when it does not say."""

    bits: int = 32
    access: str = ""

    def of(self, element: ElementTree.Element) -> _Usual:
        return _Usual(_number(element, "size", self.bits), _text(element, "access") or self.access)


@dataclass(frozen=True)
class Peripheral:
    name: str
    text: str
    base: int
    _registers: ElementTree.Element | None
    _usual: _Usual

    def registers(self) -> tuple[Register, ...]:
        """By address. Read when asked: a chip has thousands."""
        if self._registers is None:
            return ()
        found = itertools.islice(_registers_in(self._registers, "", self.base, self._usual, 0), _MOST_REGISTERS)
        return tuple(sorted(found, key=lambda register: register.address))


@dataclass(frozen=True)
class Chip:
    peripherals: tuple[Peripheral, ...]


# Where the chips Candide loads have their registers: Arm Cortex-M (with what the processor itself has there), ESP32 and RP2040.
_USUAL_PLACES = ((0x3FF00000, 0x3FF80000), (0x40000000, 0x61000000), (0xD0000000, 0xD1000000), (0xE0000000, 0x100000000))
_OF_THE_PROCESSOR = _USUAL_PLACES[-1]  # its maker's file leaves those out


def registers_at(chip: Chip | str | None, address: int, size: int) -> str:
    """What has registers among these bytes, "" for nothing: to read one may act on the chip. `chip`: a text or None when its own are not known."""
    end = address + size
    if any(address < last and end > first for first, last in ((_OF_THE_PROCESSOR,) if isinstance(chip, Chip) else _USUAL_PLACES)):
        return "the chip"
    if not isinstance(chip, Chip):
        return ""
    return next((each.name for each in chip.peripherals if each.base < end and _reaches(each, address, end)), "")


def _reaches(peripheral: Peripheral, address: int, end: int) -> bool:
    return any(register.address < end and register.address + register.size > address for register in peripheral.registers())


def file_for(chip: str, paths: Iterable[str]) -> str:
    """The SVD file of a chip among these: its maker's name for a whole line of them, "STM32F7x6" for the STM32F746NG. "" for none."""
    return max((path for path in paths if _is_of(pathlib.PurePosixPath(path), chip)), key=_how_exact, default="")


def _how_exact(path: str) -> tuple[int, str]:
    return len(pathlib.PurePosixPath(path).stem.lower().replace("x", "")), path


def _is_of(path: pathlib.PurePosixPath, chip: str) -> bool:
    """What a file's name leaves out may be the letters of a package, never a number: the ESP32 is not the ESP32-C3."""
    if path.suffix.lower() != ".svd":
        return False
    name = "".join("." if letter == "x" else re.escape(letter) for letter in path.stem.lower().replace("-", ""))
    return re.fullmatch(f"{name}[a-z]*", chip.lower()) is not None


def read_chip(data: bytes) -> Chip:
    text = data.decode("utf-8-sig", errors="replace")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise RegistersError("it declares a document type, which no SVD file needs")
    try:
        device = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError) as error:
        raise RegistersError(f"it is no XML: {error}") from error
    if device.tag != "device":
        raise RegistersError("it is no SVD file")
    elements = {_text(element, "name"): element for element in device.iterfind("peripherals/peripheral")}
    usual = _Usual().of(device)
    found = [_peripheral(element, elements, usual) for element in device.iterfind("peripherals/peripheral")]
    if not found:
        raise RegistersError("it names no peripheral")
    return Chip(tuple(sorted(found, key=lambda peripheral: peripheral.name)))


def _peripheral(element: ElementTree.Element, others: dict[str, ElementTree.Element], usual: _Usual) -> Peripheral:
    """As the one it is derived from, but for what it says itself."""
    like = others.get(element.get("derivedFrom", ""))
    usual = usual.of(like) if like is not None else usual
    registers = element.find("registers")
    if registers is None and like is not None:
        registers = like.find("registers")
    text = _text(element, "description") or (_text(like, "description") if like is not None else "")
    return Peripheral(_text(element, "name"), text, _number(element, "baseAddress"), registers, usual.of(element))


def _registers_in(held: ElementTree.Element, before: str, base: int, usual: _Usual, deep: int) -> Iterator[Register]:
    """Of a peripheral, or of a cluster: a group of registers, which may hold others."""
    if deep > _MOST_DEEP:
        return
    named = {(child.tag, _text(child, "name")): child for child in held}
    for child in held:
        if child.tag not in ("register", "cluster"):
            continue
        like = named.get((child.tag, child.get("derivedFrom", "")))
        own = usual.of(like).of(child) if like is not None else usual.of(child)
        for name, offset in _each(child):
            address = (base + offset) % _LAST_ADDRESS
            if child.tag == "cluster":
                yield from _registers_in(child if like is None or child.find("register") is not None else like, f"{before}{name}.", address, own, deep + 1)
            else:
                yield _register(child, like, before + name, address, own)


def _register(element: ElementTree.Element, like: ElementTree.Element | None, name: str, address: int, usual: _Usual) -> Register:
    fields = element.find("fields")
    if fields is None and like is not None:
        fields = like.find("fields")
    found = itertools.islice((_field(field) for field in (fields if fields is not None else ()) if field.tag == "field"), _MOST_FIELDS)
    size = usual.bits // 8 if usual.bits in (8, 16, 32, 64) else 4
    return Register(name, address, size, tuple(sorted(found, key=lambda field: -field.low)), _why_unread(element, like, usual))


def _why_unread(element: ElementTree.Element, like: ElementTree.Element | None, usual: _Usual) -> str:
    if usual.access.lower().startswith("write"):
        return "can only be written"
    said = [holder for holder in (element, like) if holder is not None]
    return "not read: that would change it" if any(holder.find(".//readAction") is not None for holder in said) else ""


def _each(element: ElementTree.Element) -> Iterator[tuple[str, int]]:
    """The name and the offset of a register, or of each of an array of them."""
    name, offset = _text(element, "name"), _number(element, "addressOffset")
    count = min(_number(element, "dim", 0), _MOST_REGISTERS)
    if not count:
        yield name, offset
        return
    indexes, step = _indexes(_text(element, "dimIndex")), _number(element, "dimIncrement")
    for place in range(count):
        yield name.replace("%s", indexes[place] if place < len(indexes) else str(place)), offset + place * step


def _indexes(said: str) -> list[str]:
    """ "0-3", or "A,B,C"."""
    if found := _INDEXES.fullmatch(said):
        first = int(found[1][:9])
        return [str(number) for number in range(first, min(int(found[2][:9]) + 1, first + _MOST_REGISTERS))]
    return [index.strip() for index in said.split(",")] if said else []


def _field(element: ElementTree.Element) -> Field:
    low, width = _bits(element)
    values = ((_text(value, "value"), _text(value, "name")) for value in element.iterfind("enumeratedValues/enumeratedValue"))
    meanings = tuple((_as_number(value), name) for value, name in itertools.islice(values, 256) if _as_number(value) is not None)
    return Field(_text(element, "name"), _text(element, "description"), low, width, meanings)


def _bits(element: ElementTree.Element) -> tuple[int, int]:
    """The lowest bit and how many: the format has three ways to say it."""
    if found := _BIT_RANGE.fullmatch(_text(element, "bitRange")):
        high, low = int(found[1][:3]), int(found[2][:3])
    elif element.find("lsb") is not None:
        high, low = _number(element, "msb"), _number(element, "lsb")
    else:
        low = _number(element, "bitOffset")
        high = low + _number(element, "bitWidth", 1) - 1
    low = min(low, 63)
    return low, min(max(high - low + 1, 1), 64 - low)


def _text(element: ElementTree.Element, tag: str) -> str:
    """On one line, of what can be shown."""
    words = " ".join((element.findtext(tag) or "").split())
    shown = "".join(letter for letter in words if letter.isprintable())
    return shown if len(shown) <= _MOST_TEXT else shown[: _MOST_TEXT - 1] + "…"


def _number(element: ElementTree.Element, tag: str, usual: int = 0) -> int:
    value = _as_number(_text(element, tag))
    return usual if value is None else value


def _as_number(said: str) -> int | None:
    """0x10, 16, or #1000 and 0b1000 for bits."""
    said = said.lower().removeprefix("+")
    try:
        value = int(said[1:], 2) if said.startswith("#") else int(said, 16 if said.startswith("0x") else 2 if said.startswith("0b") else 10)
    except ValueError:
        return None
    return value if 0 <= value < _LAST_ADDRESS else None
