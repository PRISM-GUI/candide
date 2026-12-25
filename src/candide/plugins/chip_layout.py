"""Where nextpnr put a design on the chip, from the files it writes: each cell with its place, the module and the lines of code it
comes from, and the slowest path. Pure."""

from __future__ import annotations

import json
import pathlib
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

_PLACE = re.compile(r"X(\d{1,6})/?Y(\d{1,6})/(.+)")  # X44/Y9/SLICEC.K0 on an ECP5, X3Y43/LUT0 on the others
_SOURCE = re.compile(r"(.+):(\d{1,9})\.\d+(?:-\d+\.\d+)?")
_REGISTER = re.compile(r"FF", re.IGNORECASE)
# What the synthesis adds to the name of a wire of the code: count_TRELLIS_FF_Q_3, led_DFFR_Q, sum_LUT4_F_I0
_MADE_OF = re.compile(r"_(?:TRELLIS|LUT\d|MUX\d?|L6MUX|PFUMX|CCU2C|MULT|ALU|DFF|CC_|CPE)")
_NUMBERS = re.compile(r"(\d+)")
_MOST_STEPS = 60  # of a path, in what an agent reads
_MOST_PARTS = 40


class LayoutError(ValueError):
    """The files are not there, or say no places."""


@dataclass(frozen=True, order=True)
class Source:
    path: str  # in the project
    line: int  # from 0


@dataclass(frozen=True)
class Cell:
    name: str
    kind: str  # the chip's name for it: LUT4, TRELLIS_FF
    x: int
    y: int
    slot: str  # where in its tile
    part: str  # the modules it is inside, from the top one: "u1.fifo"; "" for the top one's own
    sources: tuple[Source, ...]  # the project's, in the order of the synthesis

    @property
    def is_register(self) -> bool:
        return bool(_REGISTER.search(self.slot))


@dataclass(frozen=True)
class Step:
    """Of the slowest path: what a signal goes through, or a wire to the next cell."""

    cell: str  # where it ends
    what: str  # "logic", "routing", "clk-to-q", "setup"
    net: str
    delay: float  # nanoseconds
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Path:
    start: str
    end: str
    steps: tuple[Step, ...]

    @property
    def delay(self) -> float:
        return sum(step.delay for step in self.steps)


@dataclass(frozen=True)
class Layout:
    top: str
    cells: tuple[Cell, ...]
    path: Path | None  # the slowest

    def of_line(self, path: str, line: int, part: str | None = None) -> frozenset[int]:
        """The cells made from this line, or when none is from the nearest one above it. `part`: only those that are a module's own."""
        by_line = defaultdict(set)
        for number, cell in enumerate(self.cells):
            if part is not None and cell.part != part:
                continue
            for source in cell.sources:
                if source.path == path and source.line <= line:
                    by_line[source.line].add(number)
        return frozenset(by_line[max(by_line)]) if by_line else frozenset()

    def of_part(self, part: str) -> frozenset[int]:
        """Those of a module, with the modules inside it."""
        return frozenset(number for number, cell in enumerate(self.cells) if not part or f"{cell.part}.".startswith(f"{part}."))

    def own_of(self, part: str) -> frozenset[int]:
        """Those of a module, without the modules inside it; "": the top one."""
        return frozenset(number for number, cell in enumerate(self.cells) if cell.part == part)

    def parts(self) -> list[tuple[str, int, int]]:
        """Each module's logic and registers, its own only; the largest first."""
        registers, others = Counter(), Counter()
        for cell in self.cells:
            (registers if cell.is_register else others)[cell.part] += 1
        return sorted(((part, others[part], registers[part]) for part in registers | others), key=lambda row: (-row[1] - row[2], row[0]))


def read_layout(placed: str | bytes, report: str, root: pathlib.Path) -> Layout:
    """`placed`: what `nextpnr --write` made, `report`: `--report`."""
    try:
        modules = json.loads(placed)["modules"]
        top, module = max(modules.items(), key=lambda item: len(item[1].get("cells", {})))
        cells = tuple(_cells(module, root))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise LayoutError("the placed design cannot be read") from error
    if not cells:
        raise LayoutError("the placed design says no places")
    return Layout(top, cells, _slowest(report, root))


def _cells(module: dict, root: pathlib.Path) -> Iterator[Cell]:
    wires = _wire_names(module.get("netnames", {}))
    for name, said in module["cells"].items():
        attributes = said.get("attributes", {})
        if place := _PLACE.fullmatch(str(attributes.get("NEXTPNR_BEL", "")).strip()):
            sources = tuple(_sources(str(attributes.get("src", "")).split("|"), root))
            part = _part(name) or _part(_drives(said, wires))
            yield Cell(name, str(said.get("type", "")), int(place[1]), int(place[2]), place[3], part, sources)


def _wire_names(named: dict) -> dict[int, str]:
    """The name of each wire; of several, one from the code rather than one the synthesis made up."""
    names: dict[int, str] = {}
    for name, said in sorted(named.items(), key=lambda item: ("$" in item[0], len(item[0]))):
        for bit in said.get("bits", ()):
            if isinstance(bit, int):
                names.setdefault(bit, name)
    return names


def _drives(cell: dict, wires: dict[int, str]) -> str:
    """The name of a wire the cell drives: what is left of the module of a cell whose own name was made up."""
    ways = cell.get("port_directions", {})
    bits = (bit for port, found in cell.get("connections", {}).items() if ways.get(port) == "output" for bit in found if isinstance(bit, int))
    return min((wires[bit] for bit in bits if bit in wires), key=lambda name: "$" in name, default="")


def _part(name: str) -> str:
    r"""`u1.fifo` of `u1.fifo.count_LUT4_F` and of `$flatten\u1.\fifo.$auto$ff.cc:266`."""
    return name.removeprefix("$flatten").replace("\\", "").partition("$")[0].rpartition(".")[0]


def _sources(said: Iterable[str], root: pathlib.Path) -> Iterator[Source]:
    """Those of the project: the others are the synthesis' own library."""
    seen = set()
    for each in said:
        if (match := _SOURCE.fullmatch(each.strip())) is None:
            continue
        path = pathlib.PurePath(match[1])
        if path.is_absolute():
            if not path.is_relative_to(root):
                continue
            path = path.relative_to(root)
        source = Source(path.as_posix(), max(int(match[2]) - 1, 0))
        if ".." not in path.parts and source not in seen:
            seen.add(source)
            yield source


def _slowest(report: str, root: pathlib.Path) -> Path | None:
    """Of the paths from a clock to the same clock, which limit it; None when the report says none."""
    try:
        paths = [each for each in json.loads(report)["critical_paths"] if each["from"] == each["to"] and each["path"]]
        read = [Path(each["path"][0]["from"]["cell"], each["path"][-1]["to"]["cell"], tuple(_steps(each["path"], root))) for each in paths]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return max(read, key=lambda path: path.delay, default=None)


def _steps(said: list[dict], root: pathlib.Path) -> Iterator[Step]:
    for each in said:
        sources = tuple(_sources(map(str, each.get("sources") or ()), root))
        yield Step(str(each["to"]["cell"]), str(each["type"]), str(each.get("net", "")), float(each["delay"]), sources)


def plain(name: str) -> str:
    """The code's name in a cell's or a wire's: `u1.count` of `u1.count_TRELLIS_FF_Q_3`; one that was made up stays."""
    return name if name.startswith("$") else (_MADE_OF.split(name, maxsplit=1)[0] or name).partition("$")[0]


# Drawing


@dataclass(frozen=True)
class Box:
    """A cell on the plot: `lane` is a row, from the top."""

    cell: int
    left: float
    right: float
    lane: int


@dataclass(frozen=True)
class Plan:
    boxes: tuple[Box, ...]
    rows: tuple[str, ...]  # each lane's name: the tile's row on its first one

    def busy(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """Of the plot, the x and y with all the cells but a few far from the others, as the pins' are."""
        columns, lanes = sorted(int(box.left) for box in self.boxes), sorted(box.lane for box in self.boxes)
        few = len(self.boxes) // 50
        left, right, first, last = columns[few], columns[-1 - few] + 1, lanes[few], lanes[-1 - few] + 1
        aside, above = max((right - left) / 20, 1), max((last - first) / 20, 2)
        return (left - aside, right + aside), (-last - above, -first + above)

    def at(self, x: float, y: float) -> Box | None:
        """The one there on the plot."""
        return next((box for box in self.boxes if box.left <= x < box.right and 0 <= -y - box.lane < 1), None)

    def middle(self, box: Box) -> tuple[float, float]:
        """Of the plot, whose rows go down from 0."""
        return (box.left + box.right) / 2, -(box.lane + 0.5)


_MOST_ROWS = 8  # of cells in a tile: more go beside each other
_TILE = 0.92  # what a tile's cells take of its width


def plan(cells: tuple[Cell, ...]) -> Plan:
    """Each tile as wide as 1, its registers on the right, in the order of their slots: where in a tile they are is only in their name."""
    tiles: dict[tuple[int, int, bool], list[int]] = defaultdict(list)
    for number in sorted(range(len(cells)), key=lambda number: _natural(cells[number].slot)):
        cell = cells[number]
        tiles[cell.x, cell.y, cell.is_register].append(number)
    height = min(max(map(len, tiles.values()), default=1), _MOST_ROWS)
    first, last = min((y for _x, y, _ in tiles), default=0), max((y for _x, y, _ in tiles), default=-1)
    boxes = tuple(box for (x, y, right), inside in tiles.items() for box in _tile(x + right * _TILE / 2, (y - first) * (height + 1), inside, height))
    rows = [f"Y{y}" if row == 0 else "" for y in range(first, last + 1) for row in range(height + 1)]
    return Plan(boxes, tuple(rows))


def _tile(left: float, lane: int, inside: list[int], height: int) -> Iterator[Box]:
    columns = -(-len(inside) // height)
    width = _TILE / 2 / columns
    for place, number in enumerate(inside):
        at = left + place // height * width
        yield Box(number, at, at + width, lane + place % height)


def _natural(slot: str) -> list[tuple[int, str]]:
    """LUT2 before LUT10."""
    return [(int(piece), "") if piece.isdigit() else (-1, piece) for piece in _NUMBERS.split(slot)]


# As text


def place_text(cell: Cell) -> str:
    lines = [cell.name, f"{cell.kind}, at X{cell.x} Y{cell.y}, {cell.slot}", f"in {cell.part}" if cell.part else "", said_of(cell.sources)]
    return "\n".join(filter(None, lines))


def said_of(sources: Iterable[Source]) -> str:
    return ", ".join(f"{source.path}:{source.line + 1}" for source in sources)


def layout_text(layout: Layout) -> str:
    """For an agent: what each module takes, and the slowest path with its code."""
    said = [f"{layout.top}: {len(layout.cells)} cells placed", "", "Module: logic + registers"]
    parts = layout.parts()
    said += [f"  {part or '(top)'}: {logic} + {registers}" for part, logic, registers in parts[:_MOST_PARTS]]
    said += [f"  and {len(parts) - _MOST_PARTS} more"] if len(parts) > _MOST_PARTS else []
    if layout.path is None:
        return "\n".join(said)
    steps = layout.path.steps
    said += ["", f"Slowest path: {layout.path.delay:.2f} ns, from {layout.path.start} to {layout.path.end}"]
    said += [f"  {step.delay:5.2f} ns {step.what}: {step.net or step.cell}  {said_of(step.sources)}".rstrip() for step in steps[:_MOST_STEPS]]
    return "\n".join([*said, *([f"  and {len(steps) - _MOST_STEPS} more steps"] if len(steps) > _MOST_STEPS else [])])
