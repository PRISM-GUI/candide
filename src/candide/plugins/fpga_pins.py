"""Which pin of the board is which port of a design: the first file of pins, from the names the ports have. Pure."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from candide.plugins.hdl_new_bench import Header, Port

_PIN = re.compile(r"\w+")
_LISTS = ("leds", "buttons", "switches")
_WORDS = ("clock", "tx", "rx")
_VERILOG_RANGE = re.compile(r"(?:signed )?\[([^:\]]+):([^:\]]+)\]")
_VHDL_RANGE = re.compile(r"\w+\s*\((.+?)\s+(?:down)?to\s+(.+)\)", re.IGNORECASE)
_KINDS = (  # of a port: its direction, what its name has, the pins it takes
    ("out", re.compile(r"led", re.IGNORECASE), "leds"),
    ("out", re.compile(r"(?:^|_)txd?(?:_|$)|^uart_tx", re.IGNORECASE), "tx"),
    ("in", re.compile(r"(?:^|_)rxd?(?:_|$)|^uart_rx", re.IGNORECASE), "rx"),
    ("in", re.compile(r"(?:^|_)sw(?:itch(?:es)?)?\d*(?:_|$)", re.IGNORECASE), "switches"),
    ("in", re.compile(r"bu?t+o?n|(?:^|_)keys?\d*(?:_|$)|push|a?n?rst|reset", re.IGNORECASE), "buttons"),
)


@dataclass(frozen=True)
class Pins:
    """What a board's file says of its pins."""

    clock: str = ""
    tx: str = ""  # of the serial port of its USB, written by the chip
    rx: str = ""
    leds: tuple[str, ...] = ()
    buttons: tuple[str, ...] = ()
    switches: tuple[str, ...] = ()
    named: dict[str, str] = field(default_factory=dict)  # pins by the name of a port
    note: str = ""


@dataclass(frozen=True)
class Wired:
    text: str
    left: tuple[str, ...]  # the ports, or bits of them, that have no pin yet


def read_pins(said: object) -> Pins:
    known = {*_LISTS, *_WORDS, "named", "note"}
    if not isinstance(said, dict) or not set(said) <= known:
        raise ValueError(f"pins has some of {', '.join(sorted(known))}")
    lists = {name: said.get(name, []) for name in _LISTS}
    named, note = said.get("named", {}), said.get("note", "")
    if not all(isinstance(each, list) for each in lists.values()) or not isinstance(named, dict) or not isinstance(note, str):
        raise ValueError("pins has lists of pins, and named has a pin for each name")
    words = [*(said[name] for name in _WORDS if name in said), *named, *named.values(), *(pin for each in lists.values() for pin in each)]
    if wrong := [word for word in words if not isinstance(word, str) or not _PIN.fullmatch(word)]:
        raise ValueError(f"{wrong[0]!r} is not a pin")
    return Pins(**{name: said.get(name, "") for name in _WORDS}, **{name: tuple(each) for name, each in lists.items()}, named=named, note=" ".join(note.split()))


def wire(title: str, family: str, clock: int, pins: Pins, design: Header, vhdl: bool) -> Wired:
    """The text of the file for the ports of the top module, as nextpnr reads it."""
    write, lines, left = _FAMILIES[family], [], []
    clocks = {port.name for port in design.clocks()[:1]}
    pools = {name: iter(getattr(pins, name)) for name in _LISTS} | {name: iter(filter(None, [getattr(pins, name)])) for name in _WORDS}
    for port in design.ports:
        pool = iter([pins.named[port.name]]) if port.name in pins.named else pools["clock"] if port.name in clocks else pools.get(_kind(port), iter(()))
        # GHDL writes every name in lower case.
        name, bits = port.name.lower() if vhdl else port.name, _bits(port, design)
        for bit in [f"{name}[?]"] if bits is None else [f"{name}[{each}]" for each in bits] if bits else [name]:
            if pin := next(pool, "") if bits is not None else "":
                lines += write.wired(bit, pin, port.kind, clock if port.name in clocks else 0)
            else:
                left.append(bit)
                lines.append(f"{write.comment} {bit}: which pin? As: {' '.join(write.wired(bit, '\u2026', port.kind, 0)[:1])}")
    said = [f"{title}: which pin is which port of {design.name}. {pins.note}".rstrip(), *([f"The clock is {clock} MHz."] if clocks else [])]
    return Wired("\n".join([*(f"{write.comment} {line}" for line in said), *write.first, *lines]) + "\n", tuple(left))


def _kind(port: Port) -> str:
    return next((kind for way, name, kind in _KINDS if way == port.kind and name.search(port.name)), "")


def _bits(port: Port, design: Header) -> list[int] | None:
    """Their numbers; none for a port of one bit, None when they are not known."""
    if port.type.lower() in ("", "signed", "std_logic", "std_ulogic", "bit"):
        return []
    match = _VERILOG_RANGE.fullmatch(port.type) or _VHDL_RANGE.fullmatch(port.type)
    ends = [_number(end, design) for end in match.groups()] if match else [None]
    if None in ends or abs(ends[0] - ends[1]) > 255:
        return None
    return list(range(min(ends), max(ends) + 1))


def _number(text: str, design: Header) -> int | None:
    """"7", or "WIDTH - 1" by the value the module gives it."""
    values = {name: value for name, _type, value in design.values}
    match = re.fullmatch(r"\s*(\w+)\s*(?:-\s*(\d{1,4}))?\s*", text)
    value = values.get(match[1], match[1]) if match else ""
    return int(value) - int(match[2] or 0) if value.isascii() and value.isdigit() and len(value) < 5 else None


# What nextpnr reads, by the family of the chip


@dataclass(frozen=True)
class _Writer:
    comment: str
    suffix: str
    wired: Callable[[str, str, str, int], list[str]]  # port, pin, direction, and MHz for the clock
    first: tuple[str, ...] = ()


def _cst(port: str, pin: str, _kind: str, clock: int) -> list[str]:
    return [f'IO_LOC "{port}" {pin};', f'IO_PORT "{port}" IO_TYPE=LVCMOS33{" PULL_MODE=NONE" if clock else ""};']


def _lpf(port: str, pin: str, kind: str, clock: int) -> list[str]:
    how = "PULLMODE=NONE" if clock else "PULLMODE=DOWN" if kind == "in" else "DRIVE=4"
    return [
        f'LOCATE COMP "{port}" SITE "{pin}";', f'IOBUF PORT "{port}" IO_TYPE=LVCMOS33 {how};',
        *([f'FREQUENCY PORT "{port}" {clock} MHZ;'] if clock else []),
    ]


def _ccf(port: str, pin: str, kind: str, clock: int) -> list[str]:
    return [f'Pin_{kind} "{port}" Loc = "{pin}"{" | SCHMITT_TRIGGER=true" if clock else ""};']


def _pcf(port: str, pin: str, _kind: str, clock: int) -> list[str]:
    return [f"set_io {port} {pin}", *([f"set_frequency {port} {clock}"] if clock else [])]


_FAMILIES = {
    "gowin": _Writer("//", ".cst", _cst),
    "ecp5": _Writer("#", ".lpf", _lpf, (
        "SYSCONFIG CONFIG_IOVOLTAGE=3.3 COMPRESS_CONFIG=ON MCCLK_FREQ=62 SLAVE_SPI_PORT=DISABLE MASTER_SPI_PORT=ENABLE SLAVE_PARALLEL_PORT=DISABLE;",)),
    "gatemate": _Writer("##", ".ccf", _ccf),
    "ice40": _Writer("#", ".pcf", _pcf),
}


def suffix_of(family: str) -> str:
    return _FAMILIES[family].suffix


# The project's file


def with_said(text: str, said: Iterable[tuple[str, str]]) -> str:
    """fpga.toml with these names and values, in place of those it has; the rest, its comments too, as it was."""
    lines = text.splitlines()
    for name, value in said:
        there = next((at for at, line in enumerate(lines) if re.match(rf"\s*{name}\s*=", line)), None)
        lines[len(lines) if there is None else there : len(lines) if there is None else there + 1] = [f'{name} = "{value}"'] if value else []
    return "\n".join(lines) + "\n"
