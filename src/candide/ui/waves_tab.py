"""The Waves tab: the signals of the last simulation on the left, their waves on the right. The drawing is text
(core/waves_draw.py) in a terminal nobody types in: it gives colours, exact blocks, the mouse and its size."""

from __future__ import annotations

import dataclasses
import functools
import logging
from collections.abc import Callable

import prism

from candide.core.last_word import LastWord
from candide.core.location import Location, Position, Range
from candide.core.vcd import Signal, Waves, WavesError
from candide.core.wave_files import SUFFIXES
from candide.core.waves_compare import Compared, summary
from candide.core.waves_draw import HEADER, drawn, left_width, lines_of_a_row, name_width
from candide.core.waves_kept import WavesKept
from candide.core.waves_view import (
    RADICES, Row, View, at_change, at_time, first_signals, fitted, moved, next_radix, pointed, scrolled, selected, shifted, signals_named,
    with_radix, with_rows, zoomed,
)
from candide.ui.waves_input import ASK_MOUSE, Heard, heard
from candide.ui.waves_open import OpenWaves, read_beside

WAVES_KEY = "waves:"  # its tab among the files; no file in the workspace is named so
NOTHING = "Nothing was simulated yet: Simulate runs the test bench and shows its waves here."
HOW = "Click: values at that time. Drag or wheel: move or zoom. Right click: more. Left, Right: from change to change. M: measure from here. C: go to the code. D: to the next difference, when compared."
_LOGGER = logging.getLogger(__name__)
_LAST_WRITE_SECONDS = 2.0
_AS = {"hex": "Show as Hexadecimal", "dec": "Show as Decimal", "signed": "Show as Signed", "bin": "Show as Binary"}
_CLOSER = 1.5
_MOST_NAMED = 20
_QUIET = b"\x1b[?25l\x1b[?7l"  # no cursor of its own, no line that wraps


class SignalTree:
    """The modules and their signals (a prism.TreeSource); a tick shows a signal."""

    def __init__(self) -> None:
        self.toggle = lambda signal, on: None
        self._nodes: list[tuple[str, ...]] = []  # by id: a module's or a signal's path
        self._ids: dict[tuple[str, ...], int] = {}
        self._children: dict[tuple[str, ...], list[tuple[str, ...]]] = {(): []}
        self._signals: dict[tuple[str, ...], Signal] = {}
        self._shown: set[str] = set()

    def show(self, waves: Waves) -> None:
        self._children, self._signals = {(): []}, {}
        for signal in waves.signals:
            self._add_scope(signal.scope)
            node = (*signal.scope, signal.name)
            if node not in self._signals:
                self._children[signal.scope].append(node)
            self._signals[node] = signal

    def tick(self, shown: set[str]) -> None:
        self._shown = shown

    def modules(self) -> list[int]:
        return [self._id(node) for node in self._children if node]

    def signal(self, node: int) -> Signal | None:
        return self._signals.get(self._nodes[node])

    def _add_scope(self, scope: tuple[str, ...]) -> None:
        for depth in range(1, len(scope) + 1):
            if scope[:depth] not in self._children:
                self._children[scope[:depth]] = []
                self._children[scope[: depth - 1]].append(scope[:depth])

    def _id(self, node: tuple[str, ...]) -> int:
        if node not in self._ids:
            self._ids[node] = len(self._nodes)
            self._nodes.append(node)
        return self._ids[node]

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._children[()])

    def root_at(self, index: int) -> int:
        return self._id(self._children[()][index])

    def child_count(self, node: int) -> int:
        return len(self._children.get(self._nodes[node], ()))

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._children[self._nodes[node]][index])

    def has_children(self, node: int) -> bool:
        return self._nodes[node] in self._children

    def parent(self, node: int) -> int | None:
        path = self._nodes[node]
        return self._id(path[:-1]) if len(path) > 1 and (path in self._children or path in self._signals) else None

    def label(self, node: int) -> str:
        signal = self.signal(node)
        width = f" [{signal.width}]" if signal is not None and signal.kind == "bits" and signal.width > 1 else ""
        return self._nodes[node][-1] + width

    def checked(self, node: int) -> bool | None:
        signal = self.signal(node)
        return None if signal is None else signal.path in self._shown

    def set_checked(self, node: int, on: bool) -> None:
        if (signal := self.signal(node)) is not None:
            self.toggle(signal, on)


class WavesSide:
    """Held by the window, `w`: its wv_* fields. UI thread, but for reading the file."""

    def __init__(self, window):
        self.w = window
        self.view = View()
        self.waves: Waves | None = None
        self.beside: Compared | None = None
        self._open = OpenWaves(window.core.workspace.root, self._simulations)
        self._shown = self._against = ""  # titles of what is open; "" for nothing beside
        self._bench, self._number = "", 0  # of the waves that were read
        self._were_read = (None, None)
        self._compared_with = ""
        self._reading = self._read_again = False
        self._size = (0, 0)
        self._terminal = None
        self._pressed: Heard | None = None
        self._dragged = False
        self._menu_time: int | None = None  # under the pointer when the menu was asked for
        self._kept = WavesKept(window.core.persist_dir)
        self._saver = LastWord(self._kept.write, lambda error: _LOGGER.warning("the chosen waves are not kept: %s", error))
        window.wv_source.toggle = self._toggle
        window.wv_radix.observe(self._radix_picked)
        window.wv_note.value = NOTHING
        window.wv_open.observe(lambda _clicks: self._pick_shown())
        window.wv_against.observe(lambda _clicks: self._pick_against())
        for button, act in (
            (window.wv_run, self.simulate),
            (window.wv_fit, lambda: self._show(fitted(self.view, self.waves, self._room))),
            (window.wv_closer, lambda: self._zoom(_CLOSER)),
            (window.wv_further, lambda: self._zoom(1 / _CLOSER)),
            (window.wv_before, lambda: self._step(False)),
            (window.wv_after, lambda: self._step(True)),
        ):
            button.observe(lambda _clicks, act=act: act() if self.waves is not None or act == self.simulate else None)
        window.wv_signals.observe_activate(self._go_to_code)
        window.wv_menu.on_choice(lambda _label: self._go_to_code(window.wv_signals.selected))
        window.wv_row_menu.on_open(self._offered)
        window.wv_row_menu.on_choice(self._chosen)
        self._stop = window.core.facts.observe_runs(lambda _run: window._post(self.refresh))

    def stop(self) -> None:
        self._stop()
        if not self._saver.close(_LAST_WRITE_SECONDS):
            _LOGGER.warning("the last choice of waves is not written")

    @property
    def there(self) -> bool:
        return self.w._meson.system == "fpga"

    def build(self, vb) -> None:
        w = self.w
        tools = [w.wv_run] if self.there else []
        tools += [w.wv_open, w.wv_against, w.wv_further, w.wv_closer, w.wv_fit, w.wv_before, w.wv_after, w.wv_radix, w.wv_note]
        vb.vstack(
            lambda: (
                vb.hstack(lambda: [vb.widget(each) for each in tools]),
                vb.split(
                    [lambda: self._build_signals(vb), lambda: self._build_waves(vb)],
                    sizes=[200, 800],
                ),
            )
        )

    def _build_signals(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.tree(w.wv_signals, detail=False, filter=True), vb.context_menu(w.wv_menu)))

    def _build_waves(self, vb) -> None:
        vb.vstack(lambda: (vb.terminal(self._canvas()), vb.context_menu(self.w.wv_row_menu)))

    def _canvas(self):
        if self._terminal is None:
            self._terminal = self.w.new_terminal(scrollback=0, app_keys=list(filter(None, self.w._keys.values())))
            self._terminal.on_resize(self._resized)
            self._terminal.on_input(self.hear)
            self._terminal.feed(_QUIET + ASK_MOUSE)
        return self._terminal

    def show(self, bench: str = "") -> None:
        """Opens the tab on the last simulation, or the last one of `bench`."""
        if self._open_tab() and (run := self._last_run(bench)) is not None:
            self._show_waves(run.title)

    def _open_tab(self) -> bool:
        if not prism.has_terminal:
            self.w.status.value = "This build of PRISM has no terminal, which draws the waves"
            return False
        self.w._open_tool_tab(WAVES_KEY)
        return True

    @property
    def _tab_is_open(self) -> bool:
        return WAVES_KEY in self.w.open_files.to_list()

    # What is shown, and beside what

    def takes(self, path: str) -> bool:
        return path.lower().endswith(SUFFIXES) and prism.has_terminal

    def open_file(self, path: str) -> None:
        if self._open_tab():
            self._open.open(path)
            self._show_waves(path)

    def files_changed(self, paths: set[str]) -> None:
        if self._open.changed(paths) & {self._shown, self._against} and self._tab_is_open:
            self._read()

    def _show_waves(self, title: str) -> None:
        self._shown = title
        if self._against == title:
            self._against = ""
        self._read()

    def _compare(self, title: str) -> None:
        self._against = title
        self._read()

    def _close(self, path: str) -> None:
        self._open.close(path)
        if path == self._against:
            self._compare("")
        elif path == self._shown:
            self._show_waves(next(iter(self._open.all()), ""))

    def _pick_shown(self) -> None:
        there = self._open.all()
        self.w._quick.choose(
            [(_label(each), functools.partial(self._show_waves, title)) for title, each in there.items()],
            "Which waves to show; a right click compares with them, or closes a file" if there else NOTHING,
            menus={_label(each): self._row_menu(title) for title, each in there.items()},
        )

    def _pick_against(self) -> None:
        others = {title: each for title, each in self._open.all().items() if title != self._shown}
        stop = [("Nothing: stop comparing", functools.partial(self._compare, ""))] if self._against else []
        self.w._quick.choose(
            stop + [(_label(each), functools.partial(self._compare, title)) for title, each in others.items()],
            "Compare with which waves?" if others else "Nothing to compare with yet: simulate again, or open a .vcd file",
        )

    def _row_menu(self, title: str) -> list[tuple[str, Callable[[], None]]]:
        beside = [(f"Compare with {title}", functools.partial(self._compare, title))] if title != self._shown else []
        close = [(f"Close {title}", functools.partial(self._close, title))] if self._open.is_file(title) else []
        return beside + close

    # A simulation

    def simulate(self) -> None:
        """Runs the shown file's test bench, else the last one, and shows its waves."""
        before = self._last_run()
        future = self.w._run_command("fpga.simulate", worker=self.w.core.builder, bench=self._bench_shown())
        future.add_done_callback(lambda done: self.w._post(lambda: self._simulated(before, done)))

    def refresh(self) -> None:
        """After a run: the last waves of the same test bench."""
        if self._shown and self._tab_is_open and tuple(map(_identity, self._wanted())) != self._were_read:
            self._read()

    def _bench_shown(self) -> str:
        tests = self.w._meson.model().tests
        return next((test.name for test in tests if test.path == self.w.current_path), "")

    def _simulations(self) -> list:
        return self.w.core.commands.run("fpga.simulations") if self.there else []

    def _last_run(self, bench: str = ""):
        return self.w.core.commands.run("fpga.simulated", bench=bench) if self.there else None

    def _simulated(self, before, done) -> None:
        if done.cancelled() or done.exception() is not None or done.result().cancelled:
            return
        run = self._last_run()
        if run is not None and run != before:
            self.show()
        elif done.result().errors:
            self.w._reveal_panel("problems")

    # Reading

    def _wanted(self) -> tuple:
        """What to show, and what to show beside it: None for nothing."""
        there = self._open.all()
        return there.get(self._shown), there.get(self._against)

    def _read(self) -> None:
        """One read at a time, and once more for what was asked or changed during it: a simulator writes its file bit by bit."""
        if self._reading:
            self._read_again = True
            return
        shown, other = self._wanted()
        if shown is None:
            self._not_read(NOTHING)
            return
        self._reading, self._read_again = True, False
        known = self.waves if _identity(shown) == self._were_read[0] else None
        future = self.w._runner.submit(read_beside, shown, other, known, self.w.core.workspace.root)
        future.add_done_callback(lambda done: self.w._post(lambda: self._arrived(shown, other, done)))

    def _arrived(self, shown, other, done) -> None:
        self._reading = False
        if self.w._closed:
            return
        if shown.title == self._shown:
            self._loaded(shown, other, done)
        if self._read_again:
            self._read()

    def _not_read(self, why: str) -> None:
        self.waves = self.beside = None
        self._were_read = (None, None)
        self.w.wv_note.value = why
        self._say_titles()
        self._draw()

    def _say_titles(self) -> None:
        self.w.wv_open.text = f"{self._shown or 'No waves'} \u25be"
        self.w.wv_against.text = f"Beside: {self._against} \u25be" if self._against else "Compare \u25be"

    def _loaded(self, shown, other, done) -> None:
        try:
            waves, beside, why_not = done.result()
        except WavesError as error:
            self._not_read(f"{shown.title}: {error}")
            return
        if waves is not self.waves:
            self._take(shown, waves)
        self._bench, self._number, self.beside = shown.bench, shown.number, beside
        self._were_read = _identity(shown), _identity(other)
        self._go_to_first_difference("" if beside is None else other.title)
        self.w.wv_note.value = "  ".join(filter(None, [why_not, beside and summary(waves, beside), _said(shown), waves.note]))
        self._say_titles()
        self._rows_changed()

    def _take(self, shown, waves: Waves) -> None:
        before = self.view
        self.waves = waves
        self.view = _kept(before, waves) if self._bench == shown.bench else View()
        if not self.view.rows:
            self.view = View(self._kept.rows(shown.bench, waves) or tuple(map(Row, first_signals(waves))))
            self.view = fitted(self.view, waves, self._room)
        if shown.failed_at is not None:
            self.view = at_time(self.view, waves, self._room, shown.failed_at.in_units_of(waves.exponent))
        self.w.wv_source.show(waves)
        self.w.wv_signals.refresh()
        self.w.wv_signals.expand_all(self.w.wv_source.modules()[:20])

    def _go_to_first_difference(self, title: str) -> None:
        """When the user begins to compare, not after each run."""
        if title != self._compared_with and self.beside is not None and self.beside.starts:
            self.view = at_time(self.view, self.waves, self._room, self.beside.starts[self.beside.differing[0]][0])
        self._compared_with = title

    # To the code and from it

    def show_named(self, names: list[str], inside: tuple[str, ...] = ()) -> None:
        """The signals of those names, of the module at the end of `inside` when it has some, and the first of them selected."""
        if self.waves is None:
            self.w.status.value = "Nothing was simulated yet: there are no waves"
            return
        found = [signal for name in names for signal in signals_named(self.waves, name, inside)]
        if not found:
            self.w.status.value = f"No signal of the waves is named {' nor '.join(names)}" if names else "No name at the caret"
        elif self._open_tab():
            self.view = with_rows(self.view, found[:_MOST_NAMED])
            self._rows_chosen()

    def _go_to_code(self, node: int | None) -> None:
        if node is not None and (signal := self.w.wv_source.signal(node)) is not None:
            self._open_code(signal)

    def _open_code(self, signal: Signal) -> None:
        future = self.w._runner.submit(self.w.core.commands.run, "fpga.where", signal=signal.path)
        future.add_done_callback(lambda done: self.w._post(lambda: self._found(signal, done)))

    def _found(self, signal: Signal, done) -> None:
        places = [] if done.cancelled() or done.exception() is not None else done.result()
        if not places:
            self.w.status.value = f"Where {signal.path} is in the code is not known"
        elif len(places) == 1:
            self._go_to(places[0])
        else:
            rows = [(f"{place.module}  {place.path}:{place.line + 1}", functools.partial(self._go_to, place)) for place in places]
            self.w._quick.choose(rows, f"Several modules have a signal {signal.name}: which one?")

    def _go_to(self, place) -> None:
        at = Position(place.line, 0)
        self.w._jump_to(self.w._here(), Location(place.path, Range(at, at)), "")

    # Beside other waves

    def _to_difference(self, forward: bool = True) -> None:
        """The cursor where a signal shown becomes other, from where it is, and that signal selected."""
        paths = [row.signal.path for row in self.view.rows]
        here = self.view.cursor if self.view.cursor is not None else -1 if forward else self.waves.end + 1
        if (found := self.beside.next_start(paths, here, forward)) is None:
            self.w.status.value = f"The signals shown do not begin to differ {'after' if forward else 'before'} the cursor"
            return
        view = selected(self.view, paths.index(found[1]), self._lines)
        self._show(at_time(view, self.waves, self._room, found[0]))

    def _add_differing(self) -> None:
        now = {signal.path: signal for signal in self.waves.signals}
        self.view = with_rows(self.view, [now[path] for path in self.beside.differing[:_MOST_NAMED]])
        self._rows_chosen()

    # The rows

    def _toggle(self, signal: Signal, on: bool) -> None:
        rows = [row for row in self.view.rows if row.signal.path != signal.path]
        self.view = dataclasses.replace(self.view, rows=tuple([*rows, Row(signal)] if on else rows))
        self._rows_chosen()

    def _rows_chosen(self) -> None:
        """By the user: kept for the next time."""
        self._keep()
        self._rows_changed()

    def _keep(self) -> None:
        self._kept.note(self._bench, self.view.rows)
        self._saver.put(self._kept.text())

    def _rows_changed(self) -> None:
        self.w.wv_source.tick({row.signal.path for row in self.view.rows})
        self.w.wv_signals.refresh()
        self._show(selected(self.view, self.view.selected, self._lines))

    def _radix_picked(self, radix: str | None) -> None:
        rows = self.view.rows
        if radix in RADICES and rows and rows[self.view.selected].radix != radix:
            self._show(with_radix(self.view, self.view.selected, radix))

    # The picture

    @property
    def _room(self) -> int:
        """Columns of waves."""
        return max(self._size[0] - left_width(self.view.rows), 1)

    @property
    def _lines(self) -> int:
        """Rows in sight."""
        return max((self._size[1] - HEADER) // lines_of_a_row(self.beside), 1)

    def _row_at(self, line: int) -> int | None:
        row = self.view.top + (line - HEADER) // lines_of_a_row(self.beside)
        return row if line >= HEADER and row < len(self.view.rows) else None

    def _resized(self, columns: int, lines: int) -> None:
        whole = self.waves is not None and self.view == fitted(self.view, self.waves, self._room)
        self._size = columns, lines
        self._show(fitted(self.view, self.waves, self._room) if whole else self.view)

    def _show(self, view: View) -> None:
        chosen = [row.radix for row in view.rows] != [row.radix for row in self.view.rows]
        self.view = view
        if chosen:
            self._keep()
        if view.rows:
            self.w.wv_radix.value = view.rows[view.selected].radix
        self._draw()

    def _draw(self) -> None:
        columns, lines = self._size
        if self._terminal is None or columns == 0:
            return
        picture = [] if self.waves is None else drawn(self.waves, self.view, columns, lines, self.beside)
        self._terminal.feed(b"\x1b[H" + "\r\n".join(f"{line}\x1b[K" for line in picture).encode() + b"\x1b[J")

    def _zoom(self, factor: float, column: float | None = None) -> None:
        if column is None:  # about the cursor when it is in sight
            at = -1 if self.view.cursor is None else self.view.column_of(self.view.cursor)
            column = at if 0 <= at < self._room else self._room / 2
        self._show(zoomed(self.view, self.waves, self._room, factor, column))

    def _step(self, forward: bool) -> None:
        self._show(at_change(self.view, self.waves, self._room, forward))

    # The keys and the mouse

    def hear(self, data: bytes) -> None:
        if self.waves is None:
            return
        for each in heard(data):
            if each.what == "key":
                self._key(each.key)
            else:
                self._mouse(each)

    def _key(self, key: str) -> None:
        view, waves, room = self.view, self.waves, self._room
        act = {
            "left": lambda: at_change(view, waves, room, False),
            "right": lambda: at_change(view, waves, room, True),
            "up": lambda: selected(view, view.selected - 1, self._lines),
            "down": lambda: selected(view, view.selected + 1, self._lines),
            "home": lambda: moved(view, waves, room, -float("inf")),
            "end": lambda: moved(view, waves, room, float("inf")),
            "page_up": lambda: moved(view, waves, room, -room / 2),
            "page_down": lambda: moved(view, waves, room, room / 2),
            "f": lambda: fitted(view, waves, room),
            "r": lambda: next_radix(view, view.selected) if view.rows else view,
            "m": lambda: dataclasses.replace(view, marker=None if view.marker == view.cursor else view.cursor),
        }.get(key)
        if act is not None:
            self._show(act())
        elif key in ("+", "="):
            self._zoom(_CLOSER)
        elif key == "-":
            self._zoom(1 / _CLOSER)
        elif key == "c" and view.rows:
            self._open_code(view.rows[view.selected].signal)
        elif key == "delete" and view.rows:
            self._toggle(view.rows[view.selected].signal, False)
        elif key in ("d", "D") and self.beside is not None:
            self._to_difference(forward=key == "d")

    def _mouse(self, at: Heard) -> None:
        column = at.column - left_width(self.view.rows)
        if at.what.startswith("wheel"):
            self._wheel(at.what == "wheel_up", column)
        elif at.what == "menu":
            self._right_click(at, column)
        elif at.what == "press":
            self._pressed, self._dragged = at, False
        elif at.what == "drag" and self._pressed is not None:
            by = self._pressed.column - at.column
            if by and self._pressed.column >= left_width(self.view.rows):
                self._dragged, self._pressed = True, at
                self._show(moved(self.view, self.waves, self._room, by))
        elif at.what == "release":
            if self._pressed is not None and not self._dragged:
                self._click(at, column)
            self._pressed = None

    def _right_click(self, at: Heard, column: int) -> None:
        """The row under the pointer is selected; PRISM then opens the menu, which asks `_offered`."""
        row = self._row_at(at.line)
        self._menu_time = pointed(self.view, self.waves, column, row).cursor if column >= 0 else None
        if row is not None:
            self._show(selected(self.view, row, self._lines))

    def _offered(self) -> list[str]:
        """What the right click offers, a line between the groups."""
        return [label for group in self._groups() for label in ("-", *group)][1:]

    def _chosen(self, label: str) -> None:
        for group in self._groups():
            if label in group:
                group[label]()
                return

    def _groups(self) -> list[dict[str, Callable[[], None]]]:
        """Of the selected row, of the time under the pointer, of the whole."""
        if self.waves is None:
            return []
        view, at = self.view, self._menu_time
        measures = {}
        if at is not None:
            measures["Measure from Here"] = lambda: self._show(dataclasses.replace(view, marker=at))
        if view.marker is not None:
            measures["Stop Measuring"] = lambda: self._show(dataclasses.replace(view, marker=None))
        differences = {}
        if self.beside is not None and self.beside.starts:
            differences = {"Next Difference": self._to_difference, "Add What Differs": self._add_differing}
        if self.beside is not None:
            differences["Stop Comparing"] = lambda: self._compare("")
        whole = {"Show the Whole Simulation": lambda: self._show(fitted(view, self.waves, self._room))}
        return [group for group in (*self._row_groups(view), measures, differences, whole) if group]

    def _row_groups(self, view: View) -> list[dict[str, Callable[[], None]]]:
        if not view.rows:
            return []
        row = view.rows[view.selected]
        code = {"Go to Code": lambda: self._open_code(row.signal)}
        others = [radix for radix in RADICES if radix != row.radix and row.signal.kind == "bits" and row.signal.width > 1]
        ways = {_AS[radix]: lambda radix=radix: self._show(with_radix(view, view.selected, radix)) for radix in others}
        places = {"Move Up": lambda: self._shift(-1), "Move Down": lambda: self._shift(1), "Remove": lambda: self._toggle(row.signal, False)}
        return [code, ways, places]

    def _shift(self, by: int) -> None:
        self.view = shifted(self.view, by)
        self._rows_chosen()

    def _wheel(self, up: bool, column: int) -> None:
        if column >= 0:
            self._zoom(_CLOSER if up else 1 / _CLOSER, column)
        else:
            self._show(scrolled(self.view, -3 if up else 3, self._lines))

    def _click(self, at: Heard, column: int) -> None:
        row = self._row_at(at.line)
        view = selected(self.view, row, self._lines) if row is not None else self.view
        if column >= 0:
            view = pointed(view, self.waves, column, row)
        elif row is not None and at.column >= name_width(view.rows):
            view = next_radix(view, row)
        self._show(view)


def _identity(each) -> tuple[str, int] | None:
    return None if each is None else (each.title, each.number)


def _said(shown) -> str:
    failed = "" if shown.ok else "failed" + (", the cursor is there" if shown.failed_at is not None else "")
    return "  ".join(filter(None, [failed, shown.note]))


def _label(each) -> str:
    return each.title if each.ok else f"{each.title}  (failed)"


def _kept(view: View, waves: Waves) -> View:
    """The same rows, times and cursor on the waves of another run."""
    now = {signal.path: signal for signal in waves.signals}
    rows = tuple(Row(now[row.signal.path], row.radix) for row in view.rows if row.signal.path in now)
    return dataclasses.replace(view, rows=rows, selected=min(view.selected, max(len(rows) - 1, 0)))
