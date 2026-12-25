"""A module of an FPGA design as cards and links: what the Block Diagram tab draws. Pure but for `paint`."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from candide.plugins.hdl_netlist import Box, Module, Wire

FAMILIES = {"module": "modules", "logic": "logic written here", "outside": "blocks of the chip", "port": "ports of this module"}
LOGIC_FAMILIES = {"register": "registers", "choice": "choices", "operator": "operators", "memory": "memories", "port": "from and to the module"}
STATE_FAMILIES = {"state": "states"}
SOC_FAMILIES = {"processor": "the processor", "memory": "memories", "registers": "what its programs read and write", "module": "peripherals"}
COLOURS = {"logic": "#d6a04f", "module": "#4f8fd6", "port": "#4fd67f", "processor": "#c06bd6", "memory": "#4fb8a8", "registers": "#8a8f98",
            "register": "#4f8fd6", "choice": "#d6a04f", "operator": "#8a8f98", "state": "#4fb8a8"}
_MOST_BOXES = 200
_MOST_LINES = 12
_MOST_NAMES = 2


@dataclass(frozen=True)
class Card:
    title: str
    subtitle: str
    family: str
    lines: tuple[str, ...]
    tooltip: str


@dataclass(frozen=True)
class Drawing:
    shown: tuple[int, ...]  # which boxes of the module the cards are
    cards: tuple[Card, ...]
    links: tuple[tuple[int, int, str], ...]
    wires: tuple[Wire, ...]  # what the links are
    note: str


def drawing(module: Module, words: str = "", around: str = "") -> Drawing:
    """`words`: only the boxes with these in a name, and those beside them. `around`: a box that is among those drawn."""
    found = _named(module, words) if words else {number for number, box in enumerate(module.boxes) if box.name == around}
    shown = _beside(module, found) if words else _nearest(module, _MOST_BOXES, found or {0})
    place = {box: number for number, box in enumerate(shown)}
    wires = tuple(wire for wire in module.wires if wire.source in place and wire.target in place)
    links = tuple((place[wire.source], place[wire.target], _shortened(wire.names)) for wire in wires)
    notes = [
        f"{len(shown)} of {len(module.boxes)} boxes" if len(shown) < len(module.boxes) else "",
        f"nothing here is named {words}" if words and not found else "",
        "; ".join(module.everywhere) if _has_states(module) else f"not drawn: {module.everywhere_text()}" if module.everywhere else "",
    ]
    return Drawing(shown, tuple(_card(module.boxes[box]) for box in shown), links, wires, "; ".join(filter(None, notes)))


def _has_states(module: Module) -> bool:
    return any(box.kind == "state" for box in module.boxes)


def _named(module: Module, words: str) -> set[int]:
    """The boxes that have it in their name, their module's, a register's or a wire's."""
    wanted = words.casefold()
    of_wires = {box for wire in module.wires if any(wanted in name.casefold() for name in wire.names) for box in (wire.source, wire.target)}
    names = lambda box: (box.name, box.title, *box.registers)
    return of_wires | {number for number, box in enumerate(module.boxes) if any(wanted in name.casefold() for name in names(box))}


def _beside(module: Module, found: set[int]) -> tuple[int, ...]:
    """Those found, then what a wire joins to one of them."""
    ends = [(wire.source, wire.target) for wire in module.wires]
    beside = {other for one, two in ends for box, other in ((one, two), (two, one)) if box in found}
    return tuple(sorted([*sorted(found), *sorted(beside - found)][:_MOST_BOXES]))


def _nearest(module: Module, most: int, start: set[int]) -> tuple[int, ...]:
    """The boxes, or the `most` first met from `start` along the wires: what is shown then hangs together."""
    if len(module.boxes) <= most:
        return tuple(range(len(module.boxes)))
    beside = defaultdict(list)
    for wire in module.wires:
        beside[wire.source].append(wire.target)
        beside[wire.target].append(wire.source)
    met = dict.fromkeys(sorted(start)[:most])
    ahead = deque(met)
    while len(met) < most:
        if not ahead:
            ahead.append(next(box for box in range(len(module.boxes)) if box not in met))
            met[ahead[0]] = None
        for box in beside[ahead.popleft()]:
            if box not in met and len(met) < most:
                met[box] = None
                ahead.append(box)
    return tuple(sorted(met))


def _card(box: Box) -> Card:
    place = f"{box.path}:{box.line + 1}" if box.path else ""
    if box.kind in ("input", "output"):
        return Card(box.title, "", "port", (), "")
    if box.kind == "logic":
        return Card(box.name, "registers" if box.registers else "", "logic", cut(box.registers), place)
    ports = [f"{port.direction:<3} {port}" for way in ("in", "out", "inout") for port in box.ports if port.direction == way]
    return Card(box.name, box.title, box.kind, cut(ports), place)


def cut(lines) -> tuple[str, ...]:
    more = len(lines) - _MOST_LINES
    return (*lines[:_MOST_LINES], f"+{more} more") if more > 0 else tuple(lines)


def _shortened(names: tuple[str, ...]) -> str:
    more = len(names) - _MOST_NAMES
    return ", ".join([*names[:_MOST_NAMES], *([f"+{more}"] if more > 0 else [])])


def paint(diagram, drawn: Drawing, families: dict[str, str] = FAMILIES) -> tuple[list[int], list[int]]:
    """In place of what was there; the drawing's id of each card, and of each link."""
    diagram.clear()
    diagram.set_legend(families=list(families.items()))
    ids = [
        diagram.add(
            title=card.title, subtitle=card.subtitle, family=card.family, lines=list(card.lines), tooltip=card.tooltip,
            shape="terminal" if card.family == "port" else "card",
        )
        for card in drawn.cards
    ]
    links = [diagram.connect(ids[source], ids[target], label=label) for source, target, label in drawn.links]
    diagram.tidy()
    return ids, links
