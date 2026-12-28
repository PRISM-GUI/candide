"""The Block Diagram tab of an FPGA project: a module, the modules inside it as boxes with their ports, and the wires
between them. The plugin reads the design (plugins/hdl_design.py); this shows one module and goes from one to the other."""

from __future__ import annotations

from collections.abc import Callable

from candide.core.fpga_tools import NotInstalled
from candide.core.location import Location, Position, Range
from candide.plugins.hdl_blocks import Design
from candide.plugins.hdl_netlist import Box, Module, Wire, signal_name
from candide.ui.blocks_drawing import COLOURS, FAMILIES, LOGIC_FAMILIES, SOC_FAMILIES, STATE_FAMILIES, Drawing, drawing, paint
from candide.ui.soc_drawing import soc_drawing

BLOCKS_KEY = "blocks:"  # its tab among the files; no file in the workspace is named so


def _is_among(shown: Module, modules: dict[str, Module]) -> bool:
    return any(shown is each for each in modules.values())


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
        self.system = True  # the processor and its addresses, for a design of LiteX's, and not the top module
        self.words = ""  # only what has them in a name is drawn
        self._around = ""  # a box that has to be drawn, of a module with too many
        self._wanted: tuple[Callable[[Design], tuple[tuple[str, ...], str] | None], str] | None = None  # the box to show once the design is read, and what to say without one
        self._reading = self._read_again = self._asked = False
        self._unsubscribe: Callable[[], None] | None = None
        self.needs_tool = False  # the last reading ended for want of a program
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
        self._show_wanted(lambda design: design.way_to(path, line), f"No box comes from line {line + 1} of {path}, nor from above it")

    def show_part(self, part: str) -> None:
        """The box of a module by the names to it, as "u1.fifo"."""
        self._show_wanted(lambda design: design.way_to_part(part), f"The design has no {part or 'logic of its own'}")

    def _show_wanted(self, way_in: Callable[[Design], tuple[tuple[str, ...], str] | None], without: str) -> None:
        self._wanted = way_in, without
        if self._design is None:
            self.show()
        else:
            self._go_to_wanted()

    def _go_to_wanted(self) -> None:
        (way_in, without), self._wanted = self._wanted, None
        found = way_in(self._design)
        if found is None:
            self._said(without)
            return
        self.system = self.system and bool(found[0])
        self._go(list(found[0]), around=found[1])
        for card, box in self._boxes.items():
            if box.name == found[1]:
                self.board.select(card)

    def signals(self) -> tuple[list[str], tuple[str, ...]]:
        """What the chosen wire carries, or the chosen port, and the boxes gone into where it is."""
        wire, box = self._wires.get(self.board.selected_link()), self._boxes.get(self.board.selected_card())
        names = wire.names if wire is not None else (box.name,) if box is not None and box.kind in ("input", "output", "register") else ()
        return list(dict.fromkeys(map(signal_name, names))), tuple(self._module_names())

    def on_the_chip(self) -> tuple[str, Box] | None:
        """The chosen box, and the names to the module that it is, or is in."""
        if (box := self._boxes.get(self.board.selected_card())) is None or box.kind in ("input", "output"):
            return None
        names = self._module_names()
        return ".".join([*names, box.name] if box.module in self._design.modules else names), box

    def _module_names(self) -> list[str]:
        """The boxes gone into, from the top module to the one shown."""
        way = zip(self._inside, self._modules_shown()[1:])
        return [name for name, (_, shown) in way if _is_among(shown, self._design.modules)]

    def _families(self) -> dict[str, str]:
        shown = self._modules_shown()[-1][1]
        if _is_among(shown, self._design.machines):
            return STATE_FAMILIES
        return LOGIC_FAMILIES if _is_among(shown, self._design.schematics) else FAMILIES

    def _wire_chosen(self, link: int) -> None:
        if (wire := self._wires.get(link)) is not None:
            boxes = self._design_boxes()
            self._said(f"{', '.join(wire.names) or 'a wire without a name'}: from {boxes[wire.source].name} to {boxes[wire.target].name}")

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

    def show_system(self, wanted: bool) -> None:
        if wanted != self.system:
            self.system = wanted
            if self._design is not None:
                self._go([])

    @property
    def has_system(self) -> bool:
        return self._design is not None and self._design.soc is not None

    def _shows_system(self) -> bool:
        return self.system and self.has_system and not self._inside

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
        if box is not None and self._design.of(box) is not None:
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
        self.needs_tool = isinstance(found, NotInstalled)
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
            box = next((box for box in way[-1][1].boxes if box.name == name and self._design.of(box) is not None), None)
            if box is None:
                break
            way.append((name, self._design.of(box)))
        return way

    def _path(self) -> str:
        if self._design is None:
            return ""
        (_, top), *inside = self._modules_shown()
        if self._shows_system():
            return f"{top.title}: the system"
        return " \u203a ".join([top.title, *(name if name == module.title else f"{name} ({module.title})" for name, module in inside)])

    def _draw(self, fit: bool) -> None:
        way = self._modules_shown()
        fit = fit or len(way) <= len(self._inside)
        self._inside = [name for name, _ in way[1:]]
        drawn = self._draw_system(way[0][1]) if self._shows_system() else self._draw_module(way[-1][1])
        if fit:
            self.board.fit()
        self._said(drawn.note)


    def _draw_module(self, module: Module) -> Drawing:
        drawn = drawing(module, self.words, self._around)
        cards, links = paint(self.board, drawn, self._families())
        self._boxes = {card: module.boxes[box] for card, box in zip(cards, drawn.shown)}
        self._wires = dict(zip(links, drawn.wires))
        return drawn

    def _draw_system(self, top: Module) -> Drawing:
        """A peripheral stands for its module: a double click goes in."""
        drawn, names = soc_drawing(self._design.soc, top, self.words)
        cards, _links = paint(self.board, drawn, SOC_FAMILIES)
        boxes = {box.name: box for box in top.boxes}
        self._boxes = {cards[number]: boxes[name] for number, name in names.items()}
        self._wires = {}
        return drawn


class BlocksSide:
    """Held by the window, `w`: its bl_* fields."""

    def __init__(self, window):
        import prism

        self.w = window
        for family, colour in COLOURS.items():
            prism.set_family_color(family, colour)
        self.diagram = BlockDiagram(
            window.bl_diagram,
            reader_of=lambda: window.core.hdl_design,
            open_at=self._open_at,
            say=self._say,
            spawn=window.core.builder.submit,
            post=window._post,
        )
        self._menu = window._diagram_menu(lambda: window.bl_diagram, "block diagram", {"Go to Code": self.diagram.code, "Show in Waves": self._show_in_waves, "Show on the Chip": self._show_on_the_chip})
        window.bl_back.observe(lambda _clicks: self.diagram.back())
        window.bl_again.observe(lambda _clicks: self.diagram.show())
        window.bl_code.observe(lambda _clicks: self.diagram.code())
        window.bl_filter.observe(self.diagram.filter)
        window.bl_system.observe(self.diagram.show_system)
        window.bl_setup.observe(lambda _clicks: window._setup.show())
        window.bl_waves.observe(lambda _clicks: self._show_in_waves())

    def show(self) -> None:
        self.w._open_tool_tab(BLOCKS_KEY)
        self.diagram.show()

    def show_code(self, path: str, line: int) -> None:
        self.w._open_tool_tab(BLOCKS_KEY)
        self.diagram.show_code(path, line)

    def show_part(self, part: str) -> None:
        self.w._open_tool_tab(BLOCKS_KEY)
        self.diagram.show_part(part)

    def _show_in_waves(self) -> None:
        names, inside = self.diagram.signals()
        if names:
            self.w._waves.show_named(names, inside)
        else:
            self._say(self.w.bl_path.value, "Choose a wire or a port first: its waves then show")

    def _show_on_the_chip(self) -> None:
        if (found := self.diagram.on_the_chip()) is None:
            self._say(self.w.bl_path.value, "Choose a box first: its cells then light up on the chip")
            return
        part, box = found
        of_a_line = box.kind not in ("logic", "module") and box.path
        self.w._chip.show_part(part, (box.path, box.line) if of_a_line else None, whole=box.kind == "module")

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: [vb.widget(each) for each in (w.bl_back, w.bl_code, w.bl_waves, w.bl_again)]
                          + [vb.visible_if(w.bl_has_system, lambda: vb.widget(w.bl_system))]
                          + [vb.widget(each) for each in (w.bl_path, w.bl_note)]
                          + [vb.visible_if(w.bl_needs_tool, lambda: vb.widget(w.bl_setup)), vb.widget(w.bl_filter)]),
                vb.diagram(w.bl_diagram),
                vb.context_menu(self._menu.menu),
            )
        )

    def _open_at(self, path: str, line: int) -> None:
        at = Position(line, 0)
        self.w._going.jump_to(self.w._here(), Location(path, Range(at, at)), "")

    def _say(self, path: str, note: str) -> None:
        self.w.bl_path.value, self.w.bl_note.value = path, note
        self.w.bl_needs_tool.value = self.diagram.needs_tool
        self.w.bl_has_system.value, self.w.bl_system.value = self.diagram.has_system, self.diagram.system
        if self.w.bl_filter.value.strip() != self.diagram.words:
            self.w.bl_filter.value = self.diagram.words
