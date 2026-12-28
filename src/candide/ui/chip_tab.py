"""The Chip tab of an FPGA project: where the last build put the design, over the whole chip. Each cell is a box in its tile,
coloured by module; the whole chip is behind them, tile by tile in the colour of what it holds; the slowest path is a line over
them; a cell, a module and a step of the path lead to the code, and the code to its cells."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass

from candide.core.location import Location, Position, Range
from candide.plugins.chip_changes import part_changes, path_change, signed, use_changes
from candide.plugins.chip_layout import LOGIC, Cell, Layout, LayoutError, Path, Plan, Source, Span, Step, outline_spans, place_text, plain, plan, said_of
from candide.plugins.chip_outline import WORDS, Outline, colour_of, kind_of_use

CHIP_KEY = "chip:"  # its tab among the files; no file in the workspace is named so
HOW = (
    "Each box is a cell of the chip in its tile, registers on the right, in the colour of its module, over the whole chip. The red "
    "line is the slowest path. A click on a cell says what it is, on an empty tile what the chip holds there; the wheel zooms, a "
    "drag moves"
)
_COLOURS = ("#4f8fd6", "#d6a04f", "#4fbf74", "#c065c9", "#b07d62", "#45b8b8", "#a8b545", "#8b78d8", "#d67fa8", "#8a9a5b")
_OTHERS = "#7d8794"  # the modules after those
_UNLIT = "#5a6270"
_LIT = "#ffb000"
_SLOWEST = "#ff3b30"  # no module's
_WIRES = {True: "#1c2030", False: "#ffffff"}  # in a light window, in a dark one: as far from the modules' colours
_PARTS = ("", "Module", "Logic", "Registers", "Change")
_STEPS = ("ns", "Through", "Code")
_USES = ("Of the chip", "Taken", "Of", "", "Change")
_THROUGH = {"routing": "wire {}", "clk-to-q": "register {}", "setup": "into register {}"}


@dataclass(frozen=True)
class Drawn:
    layout: Layout
    plan: Plan
    colours: dict[str, str]  # of each module
    before: Layout | None = None  # that of the build before
    outline: Outline | None = None  # the whole chip, when nextpnr said where it has what
    spans: tuple[Span, ...] = ()  # its tiles, behind the cells


def drawn(layout: Layout, before: Layout | None = None, outline: Outline | None = None) -> Drawn:
    names = [part for part, _logic, _registers in layout.parts()]
    colours = {name: _COLOURS[place] if place < len(_COLOURS) else _OTHERS for place, name in enumerate(names)}
    shown = plan(layout.cells, outline.height if outline is not None else 0)
    return Drawn(layout, shown, colours, before, outline, outline_spans(shown, outline.tiles) if outline is not None else ())


def empty_text(span: Span) -> str:
    """What a part of the outline is: which tile, but for the logic, whose tiles are drawn together."""
    return WORDS[span.kind] if span.kind == LOGIC else f"X{int(span.left)} Y{span.y}: {WORDS[span.kind]}"


def through(step: Step) -> str:
    return _THROUGH.get(step.what, "logic of {}").format(plain(step.net or step.cell))


def path_line(shown: Drawn, path: Path) -> tuple[list[float], list[float]]:
    """Through the middle of each cell of the path, and of the tiles its wires pass, on the plot."""
    boxes = {shown.layout.cells[box.cell].name: box for box in shown.plan.boxes}
    of_cell = lambda name: [shown.plan.middle(boxes[name])] if name in boxes else []
    places = of_cell(path.start)
    for step in path.steps:
        places += [shown.plan.middle_of_tile(x, y) for x, y in step.tiles[1:-1]]
        places += [place for place in of_cell(step.cell) if places[-1:] != [place]]
    return [x for x, _y in places], [y for _x, y in places]


def wires_line(shown: Drawn, cell: int) -> tuple[list[float], list[float]]:
    """From the middle of the cell along all it drives, on the plot."""
    box = next(box for box in shown.plan.boxes if box.cell == cell)
    tiles = shown.layout.wires_of(shown.layout.cells[cell])
    places = [shown.plan.middle(box), *(shown.plan.middle_of_tile(x, y) for x, y in tiles[1:])] if len(tiles) > 1 else []
    return [x for x, _y in places], [y for _x, y in places]


class _Rows:
    """What prism.table_field reads."""

    def __init__(self, titles: tuple[str, ...], widths: tuple[int, ...], numbers: tuple[int, ...]):
        self._titles, self._widths, self._numbers = titles, widths, numbers
        self.cells: list[tuple[str, ...]] = []
        self.colours: list[str] = []  # behind each row's first cell

    def column_count(self) -> int:
        return len(self._titles)

    def row_count(self) -> int:
        return len(self.cells)

    def header(self, col: int) -> str:
        return self._titles[col]

    def column_width(self, col: int) -> float:
        return self._widths[col]

    def align_right(self, col: int) -> bool:
        return col in self._numbers

    def cell_text(self, row: int, col: int) -> str:
        return self.cells[row][col] if row < len(self.cells) else ""

    def cell_fill(self, row: int, col: int) -> str | None:
        return self.colours[row] if col == 0 and row < len(self.colours) else None


def part_rows() -> _Rows:
    return _Rows(_PARTS, (18, 0, 60, 75, 65), (2, 3, 4))


def step_rows() -> _Rows:
    return _Rows(_STEPS, (60, 0, 150), (0,))


def use_rows() -> _Rows:
    return _Rows(_USES, (0, 60, 70, 55, 65), (1, 2, 3, 4))


class ChipSide:
    """Held by the window, `w`: its ch_* fields. UI thread, but for the reading."""

    def __init__(self, window):
        self.w = window
        self._drawn: Drawn | None = None
        self._cells: dict[str, Cell] = {}  # by name
        self._chosen: int | None = None  # the cell a click was on
        self._lit: frozenset[int] | None = None  # None: all, in their colours
        self._wanted: tuple[Callable[[Layout], frozenset[int]], str, str] | None = None  # cells to light once the design is read: which, what they are, what to say without any
        self._reading = self._again = False
        self._unsubscribe = None
        window.ch_plot.observe_click(self._clicked)
        window.ch_plot.right_click_resets = False
        window.ch_menu.on_open(self._offered)
        window.ch_menu.on_choice(lambda label: self._acts()[label]())
        window.ch_code.observe(lambda _clicks: self._open_code())
        window.ch_all.observe(lambda _clicks: self._all())
        window.ch_path.observe(lambda _shown: self.draw_lines())
        window.ch_which.observe(lambda _path: self._path_chosen())
        window.ch_parts.observe_selection(self._part_chosen)
        window.ch_steps.observe_selection(self._step_chosen)
        window.ch_steps.observe_activate(self._step_opened)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: [vb.widget(each) for each in (w.ch_code, w.ch_all, w.ch_path, w.ch_title)]),
                vb.visible_if(w.ch_has_note, lambda: vb.widget(w.ch_note)),
                vb.split(
                    [
                        lambda: vb.vstack(lambda: (vb.canvas(w.ch_plot), vb.context_menu(w.ch_menu))),
                        lambda: vb.tabs(
                            w.ch_list,
                            [
                                ("Modules", lambda vb: vb.table(w.ch_parts, stretch=1)),
                                ("Slowest Paths", self._build_paths),
                                ("Used", lambda vb: vb.table(w.ch_uses, stretch=0)),
                            ],
                        ),
                    ],
                    sizes=[900, 380],
                ),
            )
        )

    def _build_paths(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.visible_if(w.ch_has_paths, lambda: vb.widget(w.ch_which)), vb.table(w.ch_steps, stretch=1)))

    # Reading

    def show(self) -> None:
        self.w._open_tool_tab(CHIP_KEY)
        if self._reader is None:
            self._say("This is no FPGA project")
            return
        if self._unsubscribe is None:
            self._unsubscribe = self._reader.observe(lambda: self.w._post(self._read))
        self._read()

    def show_code(self, path: str, line: int) -> None:
        """The cells this line of code became."""
        self._wanted = lambda layout: layout.of_line(path, line), f"{path}:{line + 1}", f"No cell comes from line {line + 1} of {path}, nor from above it"
        self.show()

    def show_part(self, part: str, code: tuple[str, int] | None, whole: bool) -> None:
        """The cells of a module, by the names to it, as "u1.fifo"; `code`: only what this line of it became; `whole`: with the modules inside it."""
        def cells(layout: Layout) -> frozenset[int]:
            return layout.of_part(part) if whole else layout.own_of(part) if code is None else layout.of_line(*code, part)

        what = " ".join(filter(None, [part, f"{code[0]}:{code[1] + 1}" if code else "" if part else "the top module's own"]))
        self._wanted = cells, what, f"No cell of the chip is from {what}: it may have become part of others, or this was built before"
        self.show()

    def leave(self) -> None:
        """Its tab was closed: nothing is read until it is asked for."""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe, self._drawn, self._lit, self._chosen, self._wanted = None, None, None, None, None

    @property
    def _reader(self):
        return self.w.core.chip

    def _read(self) -> None:
        if self._unsubscribe is None:
            return
        if self._reading:
            self._again = True
            return
        self._reading = True
        future = self.w._runner.submit(self._read_now, self._reader, self._drawn)
        future.add_done_callback(lambda done: self.w._post(lambda: self._arrived(done)))

    @staticmethod
    def _read_now(reader, before: Drawn | None) -> tuple[Drawn, bool]:  # worker thread
        layout, outline = reader.layout(), reader.outline()
        same = before is not None and before.layout is layout and before.outline == outline
        return before if same else drawn(layout, reader.before(), outline), reader.is_old()

    def _arrived(self, done: Future) -> None:
        self._reading = False
        if self._unsubscribe is None or done.cancelled():
            return
        if (error := done.exception()) is not None:
            said = str(error) if isinstance(error, LayoutError) else f"the placed design cannot be read: {error}"
            self._say(said[:1].upper() + said[1:])
        else:
            found, old = done.result()
            self._say("The code changed since this was built: build again to see where it goes now" if old else "")
            if found is not self._drawn:
                self._show(found)
        if self._wanted is not None and self._drawn is not None:
            self._light_wanted()
        if self._again:
            self._again = False
            self._read()

    # Showing

    def _show(self, found: Drawn) -> None:
        w, self._drawn, self._lit, self._chosen = self.w, found, None, None
        layout = found.layout
        named = lambda part: part or f"{layout.top}, its own"
        changes, parts = part_changes(layout, found.before), layout.parts()
        gone = sorted(changes.keys() - {part for part, _logic, _registers in parts})
        w.ch_parts_source.cells = [("", named(part), str(logic), str(registers), signed(changes.get(part, 0))) for part, logic, registers in parts]
        w.ch_parts_source.cells += [("", named(part), "0", "0", signed(changes[part])) for part in gone]
        w.ch_parts_source.colours = [found.colours[part] for part, _logic, _registers in layout.parts()]
        self._cells = {cell.name: cell for cell in layout.cells}
        w.ch_which.options = [path.said for path in layout.paths]
        w.ch_which.value = layout.path.said if layout.path is not None else None
        w.ch_has_paths.value = len(layout.paths) > 1
        taken = use_changes(layout, found.before)
        w.ch_uses_source.cells = [(use.name, str(use.taken), str(use.of), use.share, signed(taken.get(use.kind, 0))) for use in layout.uses]
        w.ch_uses_source.colours = self._colours_of_uses()
        for table in (w.ch_parts, w.ch_uses):
            table.selection = []
            table.refresh()
        self._say_title("")
        self._draw_cells()
        self._show_path()
        w.ch_plot.x_range, w.ch_plot.y_range = found.plan.busy()

    def _show_path(self) -> None:
        """The steps of the path that is chosen, and its line."""
        path = self._path()
        self.w.ch_steps_source.cells = [(f"{step.delay:.2f}", through(step), said_of(self._code_of(step))) for step in (path.steps if path else ())]
        self.w.ch_steps.selection = []
        self.w.ch_steps.refresh()
        self.draw_lines()

    def _path_chosen(self) -> None:
        """All of its line in view, with what was."""
        self._show_path()
        if (path := self._path()) is None or not (line := path_line(self._drawn, path))[0]:
            return
        plot = self.w.ch_plot
        across, down = ((min(low, *along) - 1, max(high, *along) + 1) for (low, high), along in zip(self._drawn.plan.busy(), line, strict=True))
        plot.x_range, plot.y_range = across, down

    def _path(self) -> Path | None:
        paths = self._drawn.layout.paths if self._drawn is not None else ()
        return next((path for path in paths if path.said == self.w.ch_which.value), None)

    def _draw_cells(self) -> None:
        shown = self._drawn
        cells, boxes, spans = shown.layout.cells, shown.plan.boxes, shown.spans
        colour = lambda box: shown.colours[cells[box.cell].part] if self._lit is None else _LIT if box.cell in self._lit else _UNLIT
        self.w.ch_plot.set_spans(
            [span.left for span in spans] + [box.left for box in boxes],
            [span.right for span in spans] + [box.right for box in boxes],
            lanes=[span.lane for span in spans] + [box.lane for box in boxes],
            labels=[""] * len(spans) + [cells[box.cell].slot for box in boxes],
            lane_names=list(shown.plan.rows),
            colors=[colour_of(span.kind, self.w.light) for span in spans] + [colour(box) for box in boxes],
            tips=[empty_text(span) for span in spans] + [place_text(cells[box.cell]) for box in boxes],
            unit="", row_height=0,
        )

    def _all(self) -> None:
        """Every module in its colour, and no cell chosen."""
        self._chosen = None
        self._light(None, "")
        self.draw_lines()

    def _colours_of_uses(self) -> list[str]:
        return [colour_of(kind_of_use(use.name), self.w.light) for use in self._drawn.layout.uses]

    def draw_again(self) -> None:
        """In the colours of the window's theme."""
        if self._drawn is not None:
            self.w.ch_uses_source.colours = self._colours_of_uses()
            self.w.ch_uses.refresh()
            self._draw_cells()
            self.draw_lines()

    def draw_lines(self) -> None:
        """The chosen path, and the wires of the chosen cell."""
        shown = self._drawn
        path = self._path() if self.w.ch_path.value else None
        slowest = path_line(shown, path) if path is not None else ([], [])
        wires = wires_line(shown, self._chosen) if shown is not None and self._chosen is not None else ([], [])
        self.w.ch_plot.replace_series([(*slowest, _SLOWEST), (*wires, _WIRES[self.w.light])])

    def _say(self, note: str) -> None:
        self.w.ch_note.value, self.w.ch_has_note.value = note, bool(note)

    def _say_title(self, what: str) -> None:
        layout = self._drawn.layout
        path = f", slowest path {layout.path.took}{path_change(layout, self._drawn.before)}" if layout.path is not None else ""
        self.w.ch_title.value = what or f"{len(layout.cells)} cells{path}"

    def _light(self, cells: frozenset[int] | None, what: str) -> None:
        if self._drawn is not None:
            self._lit = cells
            self._draw_cells()
            self._say_title(what)

    def _light_wanted(self) -> None:
        (cells_in, what, without), self._wanted = self._wanted, None
        if cells := cells_in(self._drawn.layout):
            self._light(cells, f"{what}: {len(cells)} cells")
        else:
            self._say(without)

    # What the user chooses

    def _clicked(self, hit) -> None:
        if self._drawn is None or not hasattr(hit, "lane"):
            return
        shown, spans = self._drawn, len(self._drawn.spans)
        if 0 <= hit.index - spans < len(shown.plan.boxes):
            self._choose(shown.plan.boxes[hit.index - spans].cell)
        elif 0 <= hit.index < spans:
            self._say_span(shown.spans[hit.index])

    def _say_span(self, span: Span) -> None:
        self._say_title(empty_text(span))

    def _choose(self, cell: int) -> None:
        self._chosen = cell
        self._say_title(place_text(self._drawn.layout.cells[cell]).replace("\n", "   "))
        self.draw_lines()

    def _offered(self) -> list[str]:
        """Of the cell under the pointer, or of the one chosen before."""
        if self._drawn is not None and (there := self.w.ch_plot.pointer) is not None and (box := self._drawn.plan.at(*there)) is not None:
            self._choose(box.cell)
        return list(self._acts())

    def _acts(self) -> dict[str, Callable[[], None]]:
        whole = {"Show the Whole Chip": self.w.ch_plot.reset_view, "All Modules": self._all}
        if self._chosen is None or self._drawn is None:
            return whole
        part = self._drawn.layout.cells[self._chosen].part
        cells = self._drawn.layout.own_of(part)
        of_cell = {
            "Go to Code": self._open_code,
            "Show in Block Diagram": lambda: self.w._blocks.show_part(part),
            "Light Its Module": lambda: self._light(cells, f"{part or self._drawn.layout.top}: {len(cells)} cells"),
        }
        return of_cell | whole

    def _open_code(self) -> None:
        if self._chosen is None or self._drawn is None:
            self._say("Choose a cell first: its code then opens")
        else:
            self._open(self._drawn.layout.cells[self._chosen].sources)

    def _part_chosen(self, rows: list[int]) -> None:
        if self._drawn is not None and rows and rows[0] < len(parts := self._drawn.layout.parts()):
            part = parts[rows[0]][0]
            cells = self._drawn.layout.of_part(part) if part else frozenset(n for n, cell in enumerate(self._drawn.layout.cells) if not cell.part)
            self._light(cells, f"{part or self._drawn.layout.top}: {len(cells)} cells")

    def _step_chosen(self, rows: list[int]) -> None:
        if (step := self._step(rows)) is not None:
            cells = frozenset(number for number, cell in enumerate(self._drawn.layout.cells) if cell.name == step.cell)
            self._chosen = next(iter(cells), None)
            self._light(cells, f"{step.what}, {step.delay:.2f} ns, to {step.cell}")

    def _step_opened(self, row: int) -> None:
        if (step := self._step([row])) is not None:
            self._open(self._code_of(step))

    def _code_of(self, step: Step) -> tuple[Source, ...]:
        """The line itself, not all those of the cell that is gone through."""
        cell = self._cells.get(step.cell)
        return step.sources or (cell.sources[-1:] if cell is not None else ())

    def _step(self, rows: list[int]):
        path = self._path()
        return path.steps[rows[0]] if path is not None and rows and rows[0] < len(path.steps) else None

    def _open(self, sources: tuple[Source, ...]) -> None:
        """The last one: synthesis writes what a cell comes from outwards in."""
        if not sources:
            self._say("Where this is in the code is not known")
            return
        at = Position(sources[-1].line, 0)
        self.w._going.jump_to(self.w._here(), Location(sources[-1].path, Range(at, at)), "")
