"""The Block Diagram tab of an FPGA project: a module, the modules inside it as boxes with their ports, and the wires
between them. The plugin reads the design (plugins/hdl_design.py); this shows one module and goes from one to the other."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.location import Location, Position, Range
from candide.plugins.hdl_blocks import Box, Design, Module, Wire, signal_name

BLOCKS_KEY = "blocks:"  # its tab among the files; no file in the workspace is named so
FAMILIES = {"module": "modules", "logic": "logic written here", "outside": "blocks of the chip", "port": "ports of this module"}
_COLOURS = {"logic": "#d6a04f", "module": "#4f8fd6", "port": "#4fd67f"}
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
        f"not drawn: {', '.join(module.everywhere)}" if module.everywhere else "",
    ]
    return Drawing(shown, tuple(_card(module.boxes[box]) for box in shown), links, wires, "; ".join(filter(None, notes)))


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
        return Card(box.name, "registers" if box.registers else "", "logic", _cut(box.registers), place)
    ports = [f"{port.direction:<3} {port}" for way in ("in", "out", "inout") for port in box.ports if port.direction == way]
    return Card(box.name, box.title, box.kind, _cut(ports), place)


def _cut(lines) -> tuple[str, ...]:
    more = len(lines) - _MOST_LINES
    return (*lines[:_MOST_LINES], f"+{more} more") if more > 0 else tuple(lines)


def _shortened(names: tuple[str, ...]) -> str:
    more = len(names) - _MOST_NAMES
    return ", ".join([*names[:_MOST_NAMES], *([f"+{more}"] if more > 0 else [])])


def paint(diagram, drawn: Drawing) -> tuple[list[int], list[int]]:
    """In place of what was there; the drawing's id of each card, and of each link."""
    diagram.clear()
    diagram.set_legend(families=list(FAMILIES.items()))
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


class BlockDiagram:
    """UI thread only, but for the reading: `spawn(work)` runs it on a worker, `post(call)` comes back.
    `say(path, note)`: which module is shown and what there is to know of it."""

    def __init__(
        self,
        board,
        *,
        reader_of: Callable[[], object],
        open_at: Callable[[str, int], None],
        say: Callable[[str, str], None],
        spawn: Callable[[Callable[[], None]], object],
        post: Callable[[Callable[[], None]], object],
    ):
        self.board = board
        self._reader_of, self._open_at, self._say, self._spawn, self._post = reader_of, open_at, say, spawn, post
        self._design: Design | None = None
        self._inside: list[str] = []  # the boxes gone into, from the top module
        self._boxes: dict[int, Box] = {}
        self._wires: dict[int, Wire] = {}
        self.words = ""  # only what has them in a name is drawn
        self._around = ""  # a box that has to be drawn, of a module with too many
        self._wanted: tuple[str, int] | None = None  # code whose box is shown once the design is read
        self._reading = self._read_again = self._asked = False
        self._unsubscribe: Callable[[], None] | None = None
        board.on_activate(self.activated)
        board.on_link_click(self._wire_chosen)

    def show(self) -> None:
        if (reader := self._reader_of()) is None:
            self._say("", "This is no FPGA project")
            return
        if self._unsubscribe is None:
            self._unsubscribe = reader.observe(lambda: self._post(self._read))
        self._read(asked=True)

    def show_code(self, path: str, line: int) -> None:
        """The box that this code is, or is in."""
        self._wanted = path, line
        if self._design is None:
            self.show()
        else:
            self._go_to_wanted()

    def _go_to_wanted(self) -> None:
        (path, line), self._wanted = self._wanted, None
        found = self._design.way_to(path, line)
        if found is None:
            self._said(f"No box comes from line {line + 1} of {path}, nor from above it")
            return
        self._go(list(found[0]), around=found[1])
        for card, box in self._boxes.items():
            if box.name == found[1]:
                self.board.select(card)

    def signals(self) -> tuple[list[str], tuple[str, ...]]:
        """What the chosen wire carries, or the chosen port, and the boxes gone into where it is."""
        wire, box = self._wires.get(self.board.selected_link()), self._boxes.get(self.board.selected_card())
        names = wire.names if wire is not None else (box.name,) if box is not None and box.kind in ("input", "output") else ()
        return list(dict.fromkeys(map(signal_name, names))), tuple(self._inside)

    def _wire_chosen(self, link: int) -> None:
        if (wire := self._wires.get(link)) is not None:
            boxes = self._design_boxes()
            self._said(f"{', '.join(wire.names)}: from {boxes[wire.source].name} to {boxes[wire.target].name}")

    def _design_boxes(self) -> tuple[Box, ...]:
        return self._modules_shown()[-1][1].boxes

    def leave(self) -> None:
        """Its tab was closed: nothing is read until it is asked for."""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe, self._design, self._inside, self._wanted = None, None, [], None

    def back(self) -> None:
        if self._inside:
            self._go(self._inside[:-1], around=self._inside[-1])

    def filter(self, words: str) -> None:
        if words.strip() != self.words:
            self.words = words.strip()
            if self._design is not None:
                self._draw(fit=True)

    def _go(self, inside: list[str], around: str = "") -> None:
        """To another module: a filter was about the one left."""
        self._inside, self.words, self._around = inside, "", around
        self._draw(fit=True)

    def activated(self, card: int) -> None:
        box = self._boxes.get(card)
        if box is not None and box.module:
            self._go([*self._inside, box.name])
        elif box is not None:
            self._open(box)

    def code(self) -> None:
        """Opens the code of the chosen box."""
        box = self._boxes.get(self.board.selected_card())
        if box is None:
            self._said("Choose a box first: its code then opens")
        else:
            self._open(box)

    def _open(self, box: Box) -> None:
        if box.path:
            self._open_at(box.path, box.line)
        else:
            self._said(f"Where {box.name} is in the code is not known")

    def _said(self, note: str) -> None:
        self._say(self._path(), note)

    # Reading

    def _read(self, asked: bool = False) -> None:
        """One read at a time, and once more for what changed during it. `asked`: by the user, so the project's code may run for it."""
        if self._unsubscribe is None:
            return
        self._asked = self._asked or asked
        if self._reading:
            self._read_again = True
            return
        self._reading, reader, run_code, self._asked = True, self._reader_of(), self._asked, False
        self._said("Reading the design\u2026")
        self._spawn(lambda: self._read_with(reader, run_code))

    def _read_with(self, reader, run_code: bool) -> None:  # worker thread
        try:
            found = reader.design(run_code=run_code)
        except Exception as error:
            found = error
        self._post(lambda: self._arrived(found))

    def _arrived(self, found: Design | Exception) -> None:
        self._reading = False
        if self._unsubscribe is None:
            return
        if isinstance(found, Exception):
            self._said(f"There is no diagram: {found}" if self._design is None else f"Not up to date: {found}")
        else:
            first, self._design = self._design is None, found
            self._draw(fit=first)
            if self._wanted is not None:
                self._go_to_wanted()
        if self._read_again:
            self._read_again = False
            self._read()

    # Showing

    def _modules_shown(self) -> list[tuple[str, Module]]:
        """From the top module to the one shown; a box that is gone ends the way."""
        way = [(self._design.top, self._design.modules[self._design.top])]
        for name in self._inside:
            box = next((box for box in way[-1][1].boxes if box.name == name and box.module), None)
            if box is None:
                break
            way.append((name, self._design.modules[box.module]))
        return way

    def _path(self) -> str:
        if self._design is None:
            return ""
        (_, top), *inside = self._modules_shown()
        return " \u203a ".join([top.title, *(f"{name} ({module.title})" for name, module in inside)])

    def _draw(self, fit: bool) -> None:
        way = self._modules_shown()
        fit = fit or len(way) <= len(self._inside)
        self._inside = [name for name, _ in way[1:]]
        module = way[-1][1]
        drawn = drawing(module, self.words, self._around)
        cards, links = paint(self.board, drawn)
        self._boxes = {card: module.boxes[box] for card, box in zip(cards, drawn.shown)}
        self._wires = dict(zip(links, drawn.wires))
        if fit:
            self.board.fit()
        self._said(drawn.note)


class BlocksSide:
    """Held by the window, `w`: its bl_* fields."""

    def __init__(self, window):
        import prism

        self.w = window
        for family, colour in _COLOURS.items():
            prism.set_family_color(family, colour)
        self.diagram = BlockDiagram(
            window.bl_diagram,
            reader_of=lambda: window.core.hdl_design,
            open_at=self._open_at,
            say=self._say,
            spawn=window.core.builder.submit,
            post=window._post,
        )
        self._menu = window._diagram_menu(lambda: window.bl_diagram, "block diagram")
        window.bl_back.observe(lambda _clicks: self.diagram.back())
        window.bl_again.observe(lambda _clicks: self.diagram.show())
        window.bl_code.observe(lambda _clicks: self.diagram.code())
        window.bl_filter.observe(self.diagram.filter)
        window.bl_waves.observe(lambda _clicks: self._show_in_waves())

    def show(self) -> None:
        self.w._open_tool_tab(BLOCKS_KEY)
        self.diagram.show()

    def show_code(self, path: str, line: int) -> None:
        self.w._open_tool_tab(BLOCKS_KEY)
        self.diagram.show_code(path, line)

    def _show_in_waves(self) -> None:
        names, inside = self.diagram.signals()
        if names:
            self.w._waves.show_named(names, inside)
        else:
            self._say(self.w.bl_path.value, "Choose a wire or a port first: its waves then show")

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: [vb.widget(each) for each in (w.bl_back, w.bl_code, w.bl_waves, w.bl_again, w.bl_path, w.bl_note, w.bl_filter)]),
                vb.diagram(w.bl_diagram),
                vb.context_menu(self._menu.menu),
            )
        )

    def _open_at(self, path: str, line: int) -> None:
        at = Position(line, 0)
        self.w._jump_to(self.w._caret_location(), Location(path, Range(at, at)), "")

    def _say(self, path: str, note: str) -> None:
        self.w.bl_path.value, self.w.bl_note.value = path, note
        if self.w.bl_filter.value.strip() != self.diagram.words:
            self.w.bl_filter.value = self.diagram.words
