"""Where nextpnr put a design on the chip, from the files it writes: each cell with its place, the module and the lines of code it
comes from, and the slowest paths. Pure."""

from __future__ import annotations

import json
import math
import pathlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from candide.core.files import written_whole

_PLACE = re.compile(r"X(\d{1,6})/?Y(\d{1,6})/(.+)")  # X44/Y9/SLICEC.K0 on an ECP5, X3Y43/LUT0 on the others
_TILE_NAME = re.compile(r"X(\d{1,6})/?Y(\d{1,6})/")
_ECP5_SWITCH = re.compile(r"X(\d{1,6})/Y(\d{1,6})/(-?\d{1,4})_(-?\d{1,4})_(.+?)->")  # X106/Y9/0_0_F7->0_-1_V02N0501
_GOWIN_SWITCH = re.compile(r"X(\d{1,6})Y(\d{1,6})/[^/]+/([^/.]+)$")  # X2Y44/B7/E231
_GOWIN_PASSING = re.compile(r"([NSEW])(\d\d)([1-8])")
_GOWIN_WAYS = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}
_GOWIN_SHORT = re.compile(r"(X\d+Y\d+)/([NSEW])1(\d)0")
_SOURCE = re.compile(r"(.+):(\d{1,9})\.\d+(?:-\d+\.\d+)?")
_REGISTER = re.compile(r"FF", re.IGNORECASE)
# What the synthesis adds to the name of a wire of the code: count_TRELLIS_FF_Q_3, led_DFFR_Q, sum_LUT4_F_I0
_MADE_OF = re.compile(r"_(?:TRELLIS|LUT\d|MUX\d?|L6MUX|PFUMX|CCU2C|MULT|ALU|DFF|CC_|CPE|SB_)")
_BUFFER = re.compile(r"^\$(?:glbnet|iopadmap)\$|_IBUF_.*$|_\$glb_\w+$")  # around the name of a clock
_FALLING = ", falling"
_NUMBERS = re.compile(r"(\d+)")
_MOST_TILES = 1000  # of a wire that is followed: the time grows with their square
_LONGEST_NAME = 2000  # followed to a register: the time grows with its square
_MOST_STEPS = 60  # of a path, in what an agent reads
_MOST_PARTS = 40
_PLAIN = {  # the makers' names of what a chip has
    "TRELLIS_COMB": "Logic", "TRELLIS_FF": "Registers", "TRELLIS_RAMW": "Small memories", "DP16KD": "Memory blocks",
    "MULT18X18D": "Multipliers", "TRELLIS_IO": "Pins", "DCCA": "Clock lines", "EHXPLLL": "Clock makers (PLL)",
    "ICESTORM_LC": "Logic", "ICESTORM_RAM": "Memory blocks", "ICESTORM_SPRAM": "Large memories", "ICESTORM_DSP": "Multipliers", "SB_IO": "Pins",
    "SB_GB": "Clock lines", "ICESTORM_PLL": "Clock makers (PLL)", "ICESTORM_HFOSC": "Fast clock of the chip", "ICESTORM_LFOSC": "Slow clock of the chip",
    "LUT4": "Logic", "ALU": "Adders", "DFF": "Registers", "BSRAM": "Memory blocks", "IOB": "Pins", "BUFG": "Clock lines", "PLL": "Clock makers (PLL)",
}


Tile = tuple[int, int]  # x, y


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
    with_register: bool = False  # logic and its register are one cell, on an iCE40
    feeds: str = ""  # the register or the wire the sources are those of, when nothing says its own

    @property
    def is_register(self) -> bool:
        return self.with_register or bool(_REGISTER.search(self.slot))


@dataclass(frozen=True)
class Step:
    """Of the slowest path: what a signal goes through, or a wire to the next cell."""

    cell: str  # where it ends
    what: str  # "logic", "routing", "clk-to-q", "setup"
    net: str
    delay: float  # nanoseconds
    sources: tuple[Source, ...]
    tiles: tuple[Tile, ...] = ()  # those a wire passes, from the cell that drives it to `cell`


@dataclass(frozen=True)
class Path:
    start: str
    end: str
    steps: tuple[Step, ...]
    clocks: str = ""  # "clk", or from what to what: "clk to pins"
    limit: float | None = None  # nanoseconds, of a path from a clock to itself

    @property
    def delay(self) -> float:
        return sum(step.delay for step in self.steps)

    @property
    def took(self) -> str:
        return f"{self.delay:.2f} ns" + (f" of {self.limit:.2f} ns" if self.limit else "")

    @property
    def said(self) -> str:
        return f"{self.clocks}: {self.took}"


@dataclass(frozen=True)
class Use:
    """How much of one kind of thing the chip has is taken."""

    kind: str  # the maker's name
    taken: int
    of: int

    @property
    def name(self) -> str:
        return _PLAIN.get(self.kind, self.kind)

    @property
    def share(self) -> str:
        percent = 100 * self.taken / self.of
        return f"{percent:.0f} %" if percent >= 1 else "< 1 %"


@dataclass(frozen=True)
class Layout:
    top: str
    cells: tuple[Cell, ...]
    paths: tuple[Path, ...]  # the slowest between any two clocks: first those that limit a clock, the nearest to its limit before the others
    uses: tuple[Use, ...] = ()  # the fullest first
    routed: dict[str, list[str]] = field(default_factory=dict, repr=False)  # by a cell's name, the wires it drives as nextpnr wrote them

    @property
    def path(self) -> Path | None:
        return next(iter(self.paths), None)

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

    def wires_of(self, cell: Cell) -> tuple[Tile, ...]:
        """All the tiles the signals of a cell pass, as one line that comes back at the end of each branch."""
        return tuple(tile for routed in self.routed.get(cell.name, ()) for tile in branches(routed, (cell.x, cell.y)))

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
        cells, routed = tuple(_cells(module, root)), _routed(module)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise LayoutError("the placed design cannot be read") from error
    if not cells:
        raise LayoutError("the placed design says no places")
    return Layout(top, cells, _paths(report, root, module.get("netnames", {})), _uses(report), routed)


def _cells(module: dict, root: pathlib.Path) -> Iterator[Cell]:
    nets = module.get("netnames", {})
    wires = _wire_names(nets)
    own = {name: _sources_in(said, root) for name, said in module["cells"].items()}
    for name, said in module["cells"].items():
        if place := _PLACE.fullmatch(str(said.get("attributes", {}).get("NEXTPNR_BEL", "")).strip()):
            feeds = "" if own[name] else _fed_by(name, own)
            wire = plain(name)
            sources = own[feeds or name] or _sources_in(nets.get(wire, {}), root)
            part = _part(name) or _part(_drives(said, wires))
            named = plain(feeds) if feeds else wire if sources and not own[name] else ""
            clocked = str(said.get("parameters", {}).get("DFF_ENABLE", "")).endswith("1")
            yield Cell(name, str(said.get("type", "")), int(place[1]), int(place[2]), place[3], part, sources, clocked, named)


def _sources_in(said: dict, root: pathlib.Path) -> tuple[Source, ...]:
    return tuple(_sources(str(said.get("attributes", {}).get("src", "")).split("|"), root))


def _fed_by(name: str, own: dict[str, tuple[Source, ...]]) -> str:
    """The register that logic without a line is for: the synthesis forgets the line, but names it after the register, `sum_FF_Q_5_DI_LUT4_Z`."""
    while len(name) <= _LONGEST_NAME and not name.startswith("$") and "_" in name:
        name = name.rpartition("_")[0]
        if own.get(name):
            return name
    return ""


def _routed(module: dict) -> dict[str, list[str]]:
    said = ((net.get("bits", ()), str(net.get("attributes", {}).get("ROUTING", "")).strip()) for net in module.get("netnames", {}).values())
    found = {bit: routed for bits, routed in said if routed for bit in bits}  # another name of the same wire may say nothing
    wires = defaultdict(list)
    for name, cell in module["cells"].items():
        wires[name] += [found[bit] for bit in _driven(cell) if bit in found]
    return dict(wires)


def _driven(cell: dict) -> Iterator[int]:
    ways = cell.get("port_directions", {})
    return (bit for port, found in cell.get("connections", {}).items() if ways.get(port) == "output" for bit in found if isinstance(bit, int))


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
    return min((wires[bit] for bit in _driven(cell) if bit in wires), key=lambda name: "$" in name, default="")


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
        if written_whole(match[1]):
            if not path.is_relative_to(root):
                continue
            path = path.relative_to(root)
        source = Source(path.as_posix(), max(int(match[2]) - 1, 0))
        if ".." not in path.parts and source not in seen:
            seen.add(source)
            yield source


def _uses(report: str) -> tuple[Use, ...]:
    """None when the report does not say; without what a chip has one of, as its zero and its one."""
    try:
        said = [Use(str(kind), int(each["used"]), int(each["available"])) for kind, each in json.loads(report)["utilization"].items()]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return ()
    return tuple(sorted((use for use in said if use.taken > 0 and use.of > 1), key=lambda use: (-use.taken / use.of, use.kind)))


def _paths(report: str, root: pathlib.Path, nets: dict) -> tuple[Path, ...]:
    try:
        said = json.loads(report)
        limits = {clock: 1000 / each["constraint"] for clock, each in said.get("fmax", {}).items() if each["constraint"]}
        same = lambda each: each["from"] == each["to"]
        read = [(not same(each), _path(each, limits.get(each["from"].partition(" ")[2]) if same(each) else None, root, nets))
                for each in said["critical_paths"] if each["path"]]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return ()
    return tuple(path for _others, path in sorted(read, key=lambda item: (item[0], -item[1].delay / (item[1].limit or math.inf), -item[1].delay)))


def _path(said: dict, limit: float | None, root: pathlib.Path, nets: dict) -> Path:
    steps, start, end = said["path"], said["from"], said["to"]
    clocks = _clock(start).removesuffix(_FALLING) if start == end else f"{_clock(start)} to {_clock(end)}"
    return Path(steps[0]["from"]["cell"], steps[-1]["to"]["cell"], tuple(_steps(steps, root, nets)), clocks, limit)


def _clock(said: str) -> str:
    """`clk` of nextpnr's "posedge $glbnet$clk$TRELLIS_IO_IN"."""
    edge, _, net = said.partition(" ")
    if not net:
        return "pins"
    return plain(_BUFFER.sub("", net)) + (_FALLING if edge == "negedge" else "")


def _steps(said: list[dict], root: pathlib.Path, nets: dict) -> Iterator[Step]:
    for each in said:
        sources = tuple(_sources(map(str, each.get("sources") or ()), root))
        net = str(each.get("net", ""))
        ends = [tuple(each[end].get("loc") or ()) for end in ("from", "to")]
        routed = str(nets.get(net, {}).get("attributes", {}).get("ROUTING", "")) if each["type"] == "routing" else ""
        yield Step(str(each["to"]["cell"]), str(each["type"]), net, float(each["delay"]), sources, way(routed, *ends))


def way(routed: str, start: Tile, end: Tile) -> tuple[Tile, ...]:
    """The tiles from one to the other, of those the wire `routed` is in: "wire;what feeds it;strength", again and again. ()
    when it does not go there."""
    fed = _fed(routed)
    tiles = _tiles_of(fed)
    if len(tiles) > _MOST_TILES or start not in tiles or end not in tiles:
        return ()
    return _along(fed, start, end) or _way_back(_by_hops(tiles, start, end), end)


def branches(routed: str, start: Tile) -> tuple[Tile, ...]:
    """All the tiles the wire is in, from `start` and back at the end of each branch; () when it is not there, or everywhere."""
    fed = _fed(routed)
    tiles = _tiles_of(fed)
    if len(tiles) > _MOST_TILES or start not in tiles:
        return ()
    after = defaultdict(list)
    for wire in fed:
        after[_before(fed, wire)].append(wire)
    walked = _walk(after, [wire for wire in after[""] if _tile_of(wire) == start], _tile_of)
    if set(walked) == tiles:
        return walked
    after = defaultdict(list)
    for tile, before in _by_hops(tiles, start, None).items():
        if tile != before:
            after[before].append(tile)
    return _walk(after, [start], lambda tile: tile)


def _walk(after: dict, starts: list, tile_of: Callable[[Any], Tile | None]) -> tuple[Tile, ...]:
    walked, left = [], [(start, False) for start in reversed(starts)]
    while left:
        at, is_back = left.pop()
        if walked[-1:] != [tile_of(at)]:
            walked.append(tile_of(at))
        if not is_back:
            left += [step for each in after.get(at, ()) for step in ((at, True), (each, False))]
    return tuple(walked)


def _fed(routed: str) -> dict[str, str]:
    """Each piece of a wire, and the name of the one that feeds it."""
    said = routed.split(";")
    return {wire: _feeding(by) if by else "" for wire, by in zip(said[::3], said[1::3])}


def _before(fed: dict[str, str], wire: str) -> str:
    return next((name for name in _names(fed.get(wire, "")) if name in fed), "")


def _tiles_of(fed: dict[str, str]) -> set[Tile]:
    return {tile for wire in fed if (tile := _tile_of(wire)) is not None}


def _along(fed: dict[str, str], start: Tile, end: Tile) -> tuple[Tile, ...]:
    """As the signal goes; () when the names of this chip do not say it. Of several ways into the last tile, the shortest."""
    feeding, ways = set(fed.values()), []
    for wire in fed:
        if wire in feeding or _tile_of(wire) != end:
            continue
        back, seen = [], set()
        while wire and wire not in seen:
            seen.add(wire)
            back.append(_tile_of(wire))
            wire = _before(fed, wire)
        if back[-1] == start:
            ways.append(tuple(tile for place, tile in enumerate(reversed(back)) if place == 0 or tile != back[-place]))
    return min(ways, key=len, default=())


def _feeding(by: str) -> str:
    """The wire that `by`, a switch of the chip, takes the signal from; "" when its name does not say."""
    if match := _ECP5_SWITCH.match(by):
        x, y, right, down = map(int, match.groups()[:4])
        return f"X{x + right}/Y{y + down}/{match[5]}"
    if match := _GOWIN_SWITCH.match(by):
        x, y, wire = int(match[1]), int(match[2]), match[3]
        if passing := _GOWIN_PASSING.fullmatch(wire):  # E231: the wire E230 of the tile before, one tile on its way
            right, down = _GOWIN_WAYS[passing[1]]
            x, y, wire = x - right * int(passing[3]), y - down * int(passing[3]), f"{passing[1]}{passing[2]}0"
        return f"X{x}Y{y}/{wire}"
    return ""


def _names(wire: str) -> Iterator[str]:
    """A wire's, and the one Gowin's shortest have at their start, where both ways are one: EW10 for E110 and W110."""
    yield wire
    if match := _GOWIN_SHORT.fullmatch(wire):
        yield f"{match[1]}/{'SN' if match[2] in 'SN' else 'EW'}{match[3]}0"


def _tile_of(wire: str) -> Tile | None:
    return (int(match[1]), int(match[2])) if (match := _TILE_NAME.match(wire)) else None


def _by_hops(tiles: set[Tile], start: Tile, end: Tile | None) -> dict[Tile, Tile]:
    """The tree that grows from `start` one nearest tile at a time, until it has `end`, or all: each tile, and the one before it.
    simplify: where a wire passes close to itself, that can be another branch than the one the signal takes; reading the names
    of the other chips' switches, as for the ECP5 and Gowin's, would tell."""
    came = {tile: (_hops(start, tile), start) for tile in tiles - {start}}
    joined = {start: start}
    while came and end not in joined:
        tile = min(came, key=lambda each: (came[each][0], each))
        joined[tile] = came.pop(tile)[1]
        came = {each: min(known, (_hops(tile, each), tile)) for each, known in came.items()}
    return joined


def _way_back(joined: dict[Tile, Tile], end: Tile) -> tuple[Tile, ...]:
    back = [end]
    while joined[back[-1]] != back[-1]:
        back.append(joined[back[-1]])
    return tuple(reversed(back))


def _hops(one: Tile, other: Tile) -> int:
    return abs(one[0] - other[0]) + abs(one[1] - other[1])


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
class Span:
    """A part of the chip's outline on the plot: a lane of a row of tiles, from the first tile of a kind to the last that touches it."""

    left: float
    right: float
    lane: int
    kind: str
    y: int  # the row of tiles


@dataclass(frozen=True)
class Plan:
    boxes: tuple[Box, ...]
    rows: tuple[str, ...]  # each lane's name: the tile's row on its first one
    first: int  # the row of tiles at the top
    height: int  # lanes in a tile, without the empty one below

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

    def middle_of_tile(self, x: int, y: int) -> tuple[float, float]:
        return x + _TILE / 2, -((y - self.first) * (self.height + 1) + self.height / 2)


_MOST_ROWS = 8  # of cells in a tile: more go beside each other
LOGIC = "logic"  # the kind of most tiles of a chip
_TILE = 0.92  # what a tile's cells take of its width


def plan(cells: tuple[Cell, ...], chip_rows: int = 0) -> Plan:
    """Each tile as wide as 1, its registers on the right, in the order of their slots: where in a tile they are is only in their name.
    `chip_rows`: the rows of tiles the chip has, from its outline; 0: only those the cells are in."""
    tiles: dict[tuple[int, int, bool], list[int]] = defaultdict(list)
    for number in sorted(range(len(cells)), key=lambda number: _natural(cells[number].slot)):
        cell = cells[number]
        tiles[cell.x, cell.y, cell.is_register].append(number)
    height = min(max(map(len, tiles.values()), default=1), _MOST_ROWS)
    first, last = min((y for _x, y, _ in tiles), default=0), max((y for _x, y, _ in tiles), default=-1)
    if chip_rows:
        first, last = 0, max(last, chip_rows - 1)
    boxes = tuple(box for (x, y, right), inside in tiles.items() for box in _tile(x + right * _TILE / 2, (y - first) * (height + 1), inside, height))
    rows = [f"Y{y}" if row == 0 else "" for y in range(first, last + 1) for row in range(height + 1)]
    return Plan(boxes, tuple(rows), first, height)


def outline_spans(drawn: Plan, tiles: dict[str, tuple[Tile, ...]]) -> tuple[Span, ...]:
    """The whole chip behind the cells, on each lane of a row of tiles. The tiles of logic that touch are one span, which keeps a chip of
    20,000 tiles to a few thousand spans; each of the others is its own, with its edges."""
    found = []
    for kind, places in tiles.items():
        rows: dict[int, list[int]] = defaultdict(list)
        for x, y in places:
            rows[y].append(x)
        for y, xs in rows.items():
            parts = _runs(xs) if kind == LOGIC else ((x, x + _TILE) for x in xs)
            found += [Span(left, right, lane, kind, y) for left, right in parts for lane in _lanes_of(drawn, y)]
    return tuple(sorted(found, key=lambda span: (span.lane, span.left)))


def _lanes_of(drawn: Plan, y: int) -> range:
    """The lanes of a row of tiles, without the empty one below them."""
    first = (y - drawn.first) * (drawn.height + 1)
    return range(first, first + drawn.height)


def _runs(xs: list[int]) -> Iterator[tuple[int, int]]:
    """The places that touch, as one from its first to the one after its last."""
    left = right = None
    for x in sorted(xs):
        if left is None:
            left = right = x
        elif x == right + 1:
            right = x
        else:
            yield left, right + 1
            left = right = x
    if left is not None:
        yield left, right + 1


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
    lines = [cell.name, f"{cell.kind}, at X{cell.x} Y{cell.y}, {cell.slot}", f"in {cell.part}" if cell.part else "",
             (f"for {cell.feeds}: " if cell.feeds else "") + said_of(cell.sources)]
    return "\n".join(filter(None, lines))


def said_of(sources: Iterable[Source]) -> str:
    return ", ".join(f"{source.path}:{source.line + 1}" for source in sources)


def layout_text(layout: Layout) -> str:
    """For an agent: what each module takes, the slowest path with its code, and the others in a line."""
    said = [f"{layout.top}: {len(layout.cells)} cells placed", "", "Module: logic + registers"]
    parts = layout.parts()
    said += [f"  {part or '(top)'}: {logic} + {registers}" for part, logic, registers in parts[:_MOST_PARTS]]
    said += [f"  and {len(parts) - _MOST_PARTS} more"] if len(parts) > _MOST_PARTS else []
    said += ["", "Taken of the chip:", *(f"  {use.name}: {use.taken} of {use.of} ({use.share})" for use in layout.uses)] if layout.uses else []
    if layout.path is None:
        return "\n".join(said)
    steps = layout.path.steps
    summary = lambda path: f"{path.said}, from {path.start} to {path.end}"
    said += ["", f"Slowest path, {summary(layout.path)}"]
    said += [f"  {step.delay:5.2f} ns {step.what}: {step.net or step.cell}  {said_of(step.sources)}".rstrip() for step in steps[:_MOST_STEPS]]
    said += [f"  and {len(steps) - _MOST_STEPS} more steps"] if len(steps) > _MOST_STEPS else []
    return "\n".join([*said, *(["", "Others:", *(f"  {summary(path)}" for path in layout.paths[1:])] if layout.paths[1:] else [])])
