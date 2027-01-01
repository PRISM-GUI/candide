"""The Waves tab: the signals of the last simulation on the left, their waves on the right, in a PRISM plot that zooms, moves its
cursors and picks its rows by itself (core/waves_plot.py: what it is given)."""

from __future__ import annotations

import dataclasses
import functools
import logging
from collections.abc import Callable

import prism

from candide.core.build_system import build_systems
from candide.core.last_word import LastWord
from candide.core.location import Location, Position, Range
from candide.core.vcd import Signal, Waves, WavesError
from candide.core.wave_files import SUFFIXES
from candide.core.waves_compare import Compared, summary
from candide.core.waves_kept import WavesKept
from candide.core.waves_plot import WAVE_HEIGHT, Line, lines_of, next_gap, rows_moved, spaced
from candide.core.waves_unknown import unknown_text
from candide.core.waves_view import (
    CURVE_HEIGHTS, RADICES, Row, View, first_signals, names_that_fit, next_radix, next_time_it_is, reordered, selected, shifted, signals_named, values_of, with_look, with_radix,
    with_height, with_rows,
)
from candide.plugins.hdl_prove import PROVE
from candide.ui.offers import Offer
from candide.ui.waves_open import OpenWaves, read_beside

WAVES_KEY = "waves:"  # its tab among the files; no file in the workspace is named so
_NO_BENCH = "fpga-no-bench"
NOTHING = "Nothing was simulated yet: Simulate runs the test bench and shows its waves here."
HOW = "Click: values at that time. Shift and a click: measure from there. Drag or wheel: move or zoom. Drag a name: another place. Right click: more. Left, Right: from change to change. C: go to the code. D: to the next difference, when compared."
_LOGGER = logging.getLogger(__name__)
_LAST_WRITE_SECONDS = 2.0
_AS = {
    "names": "Show by Name", "hex": "Show as Hexadecimal", "dec": "Show as Decimal", "signed": "Show as Signed", "bin": "Show as Binary", "oct": "Show as Octal",
    "ascii": "Show as Letters",
}
_COLORS = {"The usual one": "", "Green": "#4cb782", "Yellow": "#d9a441", "Orange": "#e0793c", "Pink": "#d66ba0", "Purple": "#9b7fe0", "Blue": "#4f8fe8"}
_CLOSER = 1.5
_NEAR = 0.005  # of the times in sight
_MOST_NAMED = 20
_MOST_VALUES = 1000
_WIDEST_NAMED = 16  # bits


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
        self._lines: list[Line] = []  # of the plot
        self._changes: dict[tuple[int, bool], object] = {}  # by the id of a trace of `waves`, and if by name: what the plot keeps of it
        self._names: dict[str, dict[int, str]] = {}  # what the code calls the values of the signals it was asked for
        self._under_pointer: int | None = None  # a time
        self._kept = WavesKept(window.core.persist_dir)
        self._saver = LastWord(self._kept.write, lambda error: _LOGGER.warning("the chosen waves are not kept: %s", error))
        window.wv_source.toggle = self._toggle
        window.wv_radix.observe(self._radix_picked)
        window.wv_note.value = NOTHING
        window.wv_open.observe(lambda _clicks: self._pick_shown())
        window.wv_against.observe(lambda _clicks: self._pick_against())
        for button, act in (
            (window.wv_run, self.simulate),
            (window.wv_fit, self._whole),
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
        window.wv_plot.right_click_resets = False
        window.wv_plot.observe_cursors(self._cursors_moved)
        window.wv_plot.observe_picked_row(self._line_picked)
        window.wv_plot.observe_row_moved(self._line_moved)
        self._stop = window.core.facts.observe_runs(lambda _run: window._post(self.refresh))
        self._has_proofs: bool | None = None  # asked each time a menu may change: looked for once
        self._unwatch = window.core.workspace.observe_build(lambda _folder: window._post(self._sources_changed))

    def stop(self) -> None:
        self._stop()
        self._unwatch()
        if not self._saver.close(_LAST_WRITE_SECONDS):
            _LOGGER.warning("the last choice of waves is not written")

    @property
    def there(self) -> bool:
        """An FPGA's design, alone or beside what another build system builds."""
        return "fpga" in build_systems(self.w.core)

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
        plot = lambda: (vb.canvas(self.w.wv_plot), vb.context_menu(self.w.wv_row_menu))  # noqa: E731
        vb.shortcuts(self._keys(), lambda: vb.vstack(plot))

    def show(self, bench: str = "") -> None:
        """Opens the tab on the last simulation, or the last one of `bench`."""
        self.w._open_tool_tab(WAVES_KEY)
        if (run := self._last_run(bench)) is not None:
            self._show_waves(run.title)

    @property
    def _tab_is_open(self) -> bool:
        return WAVES_KEY in self.w.open_files.to_list()

    # What is shown, and beside what

    def takes(self, path: str) -> bool:
        return path.lower().endswith(SUFFIXES)

    def open_file(self, path: str) -> None:
        self.w._open_tool_tab(WAVES_KEY)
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
        if self._has_hardware("simulate"):
            self._run("fpga.simulate", bench=self._bench_shown())

    def prove(self) -> None:
        if self._has_hardware("prove"):
            self._run("fpga.prove", path=self.w.current_path or "")

    def _has_hardware(self, to: str) -> bool:
        if not self.there:
            self.w.status.value = f"Nothing to {to}: no file here describes hardware in VHDL, Verilog, Amaranth or LiteX"
        return self.there

    def _run(self, command: str, **args) -> None:
        before = self._last_run()
        future = self.w._run_command(command, worker=self.w.core.builder, **args)
        future.add_done_callback(lambda done: self.w._post(lambda: self._simulated(before, done)))

    @property
    def has_proofs(self) -> bool:
        if self._has_proofs is None:
            self._has_proofs = self.there and any(test.name.startswith(PROVE) for test in self.w.core.commands.run("fpga.model").tests)
        return self._has_proofs

    def _sources_changed(self) -> None:
        before, self._has_proofs = self._has_proofs, None
        if self.there and self.has_proofs != before:
            self.w._menu_bar.refresh()

    def new_bench(self) -> None:
        """For the module of the shown file, else the top one."""
        if not self._has_hardware("test"):
            return
        future = self.w._run_command("fpga.new_bench", path=self.w.current_path or "")
        future.add_done_callback(lambda done: self.w._post(lambda: self._written(done)))

    def _written(self, done) -> None:
        if done.cancelled() or done.exception() is not None:
            return
        self.w._offers.withdraw(_NO_BENCH)
        self.w._open(done.result(), focus=True)
        self.w.status.value = f"{done.result()} written: Run > Simulate runs it"

    def _offer_a_bench(self) -> None:
        text = "There is no test bench to simulate yet: Candide can write a first one, with a clock and every port wired."
        self.w._offers.make(Offer(_NO_BENCH, text, "Write It", self.new_bench, "Not now", kept=False, first=True))

    def refresh(self) -> None:
        """After a run: the last waves of the same test bench."""
        if self._shown and self._tab_is_open and tuple(map(_identity, self._wanted())) != self._were_read:
            self._read()

    def _bench_shown(self) -> str:
        tests = self.w._meson.model().tests
        return next((test.name for test in tests if test.path == self.w.current_path and not test.name.startswith(PROVE)), "")

    def _simulations(self) -> list:
        return self.w.core.commands.run("fpga.simulations") if self.there else []

    def _last_run(self, bench: str = ""):
        return self.w.core.commands.run("fpga.simulated", bench=bench) if self.there else None

    def _simulated(self, before, done) -> None:
        if not self.w._meson.model().tests and not self.w.core.commands.run("fpga.in_python"):
            self._offer_a_bench()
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
        self.w.wv_note.value = "  ".join(filter(None, [why_not, beside and summary(waves, beside), _said(shown), waves.note, unknown_text(waves)]))
        self._say_titles()
        self._rows_changed()
        self._go_to_first_difference("" if beside is None else other.title)

    def _take(self, shown, waves: Waves) -> None:
        before = self.view
        self.waves, self._changes, self._names = waves, {}, {}
        self.view = _kept(before, waves) if self._bench == shown.bench else View()
        if not self.view.rows:
            self.view = View(self._kept.rows(shown.bench, waves) or tuple(map(Row, first_signals(waves))))
            self.w.wv_plot.clear_graph()  # and its zoom
        if shown.failed_at is not None:
            self._go_to_time(shown.failed_at.in_units_of(waves.exponent))
        self.w.wv_source.show(waves)
        self.w.wv_signals.refresh()
        self.w.wv_signals.expand_all(self.w.wv_source.modules()[:20])

    def _go_to_first_difference(self, title: str) -> None:
        """When the user begins to compare, not after each run."""
        if title != self._compared_with and self.beside is not None and self.beside.starts:
            self._go_to_time(self.beside.starts[self.beside.differing[0]][0])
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
        else:
            self.w._open_tool_tab(WAVES_KEY)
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
        self.w._going.jump_to(self.w._here(), Location(place.path, Range(at, at)), "")

    # Beside other waves

    def _to_difference(self, forward: bool = True) -> None:
        """The cursor where a signal shown becomes other, from where it is, and that signal selected."""
        paths = [row.signal.path for row in self.view.rows]
        here = self.view.cursor if self.view.cursor is not None else -1 if forward else self.waves.end + 1
        if (found := self.beside.next_start(paths, here, forward)) is None:
            self.w.status.value = f"The signals shown do not begin to differ {'after' if forward else 'before'} the cursor"
            return
        self._select(paths.index(found[1]))
        self._go_to_time(found[0])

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
        self._show(selected(self.view, self.view.selected))
        self._ask_for_names()

    def _ask_for_names(self) -> None:
        """Of the values of what is shown, as the states of a machine: read in the code."""
        buses = [row.signal.path for row in self.view.rows if row.signal.kind == "bits" and 1 < row.signal.width <= _WIDEST_NAMED]
        if asked := [path for path in buses if path not in self._names]:
            self._names |= dict.fromkeys(asked, {})
            waves = self.waves
            future = self.w._runner.submit(self.w.core.commands.run, "fpga.value_names", signals=asked)
            future.add_done_callback(lambda done: self.w._post(lambda: waves is self.waves and self._names_found(done)))

    def _names_found(self, done) -> None:
        if done.cancelled():
            return
        if (error := done.exception()) is not None:
            _LOGGER.warning("the names of the values are not known: %r", error)
        elif names := done.result():
            self._names |= names
            self._show(self.view)

    def _with_names(self, view: View) -> View:
        rows = [row if row.names or not (names := self._names.get(row.signal.path)) else dataclasses.replace(row, names=names_that_fit(row.signal, names)) for row in view.rows]
        return dataclasses.replace(view, rows=tuple(rows))

    def _radix_picked(self, radix: str | None) -> None:
        rows = self.view.rows
        if radix in RADICES and rows and rows[self.view.selected].written != radix:
            self._show(with_radix(self.view, self.view.selected, radix))

    def _select(self, row: int) -> None:
        self.view = selected(self.view, row)
        self._say_selected()

    def _say_selected(self) -> None:
        if self.view.rows:
            self.w.wv_radix.value = self.view.rows[self.view.selected].written
            self.w.wv_plot.picked_row = next((at for at, line in enumerate(self._lines) if line.row == self.view.selected), None)

    # The plot

    def _show(self, view: View) -> None:
        chosen = [_look(row) for row in view.rows] != [_look(row) for row in self.view.rows]
        self.view = self._with_names(view)
        if chosen:
            self._keep()
        self._draw()

    def _draw(self) -> None:
        if self.waves is None:
            self._lines = []
            self.w.wv_plot.clear_graph()
            return
        self._lines = lines_of(self.view.rows, self.beside, self._against, self._changes_of)
        gap = self.w.core.settings.current.wave_gap
        said = [spaced(line.said, gap) for line in self._lines]
        self.w.wv_plot.set_waves(said, end=self.waves.end, tick=10.0**self.waves.exponent, row_height=WAVE_HEIGHT + gap, gap=gap)
        self._say_selected()

    def _changes_of(self, row: Row, signal: Signal):
        """Made once: a long simulation has millions of them."""
        trace, by_name = signal.trace, row.written == "names" and not row.curve
        if (key := (id(trace), by_name)) not in self._changes:
            bit = signal.kind == "bits" and signal.width == 1
            said = {value: row.text(value, signal) for value in set(trace.values)} if by_name else {}
            values = [said[value] for value in trace.values] if by_name else "".join(trace.values) if bit else trace.values
            self._changes[key] = trace, prism.WaveChanges(trace.times, values)
        return self._changes[key][1]

    def _cursors_moved(self, first: float | None, second: float | None) -> None:
        cursor, marker = (None if time is None else round(time) for time in (first, second))
        self.view = dataclasses.replace(self.view, cursor=cursor, marker=marker)

    def _pointed(self) -> int | None:
        """The time under the pointer, that of the selected signal's change when one is next to it."""
        if self.waves is None or (there := self.w.wv_plot.pointer) is None:
            return None
        time = min(max(round(there[0]), 0), self.waves.end)
        low, high = self.w.wv_plot.x_range
        trace = self.view.rows[self.view.selected].signal.trace if self.view.rows else None
        beside = [] if trace is None else [trace.previous_change(time + 1), trace.next_change(time)]
        near = [change for change in beside if change is not None and abs(change - time) <= (high - low) * _NEAR]
        return min(near, key=lambda change: abs(change - time), default=time)

    def _line_picked(self, line: int | None) -> None:
        if line is not None and line < len(self._lines) and (row := self._lines[line].row) is not None:
            self.view = selected(self.view, row)
            self.w.wv_radix.value = self.view.rows[row].written

    def _line_moved(self, line: int, to: int) -> None:
        self.view = reordered(self.view, rows_moved(self._lines, line, to))
        self._rows_chosen()

    def _whole(self) -> None:
        self.w.wv_plot.x_range = None

    def _go_to_time(self, time: int) -> None:
        """The cursor there, and in sight."""
        time = min(max(time, 0), self.waves.end)
        self._measure(time, self.view.marker)
        low, high = self.w.wv_plot.x_range
        if not low <= time <= high:
            self.w.wv_plot.x_range = time - (high - low) / 2, time + (high - low) / 2

    def _measure(self, cursor: int | None, marker: int | None) -> None:
        self.view = dataclasses.replace(self.view, cursor=cursor, marker=marker)
        self.w.wv_plot.cursors = cursor, marker

    def _zoom(self, factor: float) -> None:
        """About the cursor when it is in sight."""
        low, high = self.w.wv_plot.x_range
        cursor = self.view.cursor
        about = cursor if cursor is not None and low <= cursor <= high else (low + high) / 2
        self.w.wv_plot.x_range = about - (about - low) / factor, about + (high - about) / factor

    def _step(self, forward: bool) -> None:
        if not self.view.rows:
            return
        trace, here = self.view.rows[self.view.selected].signal.trace, self.view.cursor
        if here is None:
            here = -1 if forward else self.waves.end + 1
        if (time := trace.next_change(here) if forward else trace.previous_change(here)) is not None:
            self._go_to_time(time)

    def _keys(self) -> dict[str, Callable[[], None]]:
        """While the plot has the focus; it has the arrows by itself."""
        keys = {
            "F": self._whole,
            "Shift+=": lambda: self._zoom(_CLOSER),  # the key of "+", where that is one
            "=": lambda: self._zoom(_CLOSER),
            "-": lambda: self._zoom(1 / _CLOSER),
            "M": self._measure_from_cursor,
            "R": lambda: self.view.rows and self._show(next_radix(self.view, self.view.selected)),
            "C": lambda: self.view.rows and self._open_code(self.view.rows[self.view.selected].signal),
            "Delete": lambda: self.view.rows and self._toggle(self.view.rows[self.view.selected].signal, False),
            "D": lambda: self.beside is not None and self._to_difference(),
            "Shift+D": lambda: self.beside is not None and self._to_difference(forward=False),
        }
        return {key: lambda act=act: self.waves is not None and act() for key, act in keys.items()}

    def _measure_from_cursor(self) -> None:
        self._measure(self.view.cursor, None if self.view.marker == self.view.cursor else self.view.cursor)

    # The right click: the plot picks the row under it first

    def _offered(self) -> list[str]:
        """What it offers, a line between the groups."""
        self._under_pointer = self._pointed()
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
        view, at = self.view, self._under_pointer
        measures = {}
        if at is not None:
            measures["Measure from Here"] = lambda: self._measure(view.cursor, at)
        if view.marker is not None:
            measures["Stop Measuring"] = lambda: self._measure(view.cursor, None)
        if view.marker is not None and view.cursor is not None and view.marker != view.cursor:
            measures["Zoom between the Cursors"] = self._zoom_to_cursors
        differences = {}
        if self.beside is not None and self.beside.starts:
            differences = {"Next Difference": self._to_difference, "Add What Differs": self._add_differing}
        if self.beside is not None:
            differences["Stop Comparing"] = lambda: self._compare("")
        return [group for group in (*self._row_groups(view), measures, differences, self._gaps(), {"Show the Whole Simulation": self._whole}) if group]

    def _gaps(self) -> dict[str, Callable[[], None]]:
        now = self.w.core.settings.current.wave_gap
        ways = {"More Space between the Waves": next_gap(now, True), "Less Space between the Waves": next_gap(now, False)}
        return {label: functools.partial(self._set_gap, gap) for label, gap in ways.items() if gap is not None}

    def _set_gap(self, gap: int) -> None:
        self.w.core.settings.set("wave_gap", gap)
        self._draw()

    def _zoom_to_cursors(self) -> None:
        self.w.wv_plot.x_range = tuple(sorted((self.view.cursor, self.view.marker)))

    def _row_groups(self, view: View) -> list[dict[str, Callable[[], None]]]:
        if not view.rows:
            return []
        row = view.rows[view.selected]
        code = {"Go to Code": lambda: self._open_code(row.signal)}
        if row.signal.trace.values:
            code["Go to a Value\u2026"] = lambda: self._pick_value(row)
        bus = row.signal.kind == "bits" and row.signal.width > 1
        ways = {_AS[radix]: lambda radix=radix: self._show(with_radix(view, view.selected, radix)) for radix in row.ways if bus and radix != row.written}
        looks = {"Colour\u2026": self._pick_color}
        if bus or row.signal.kind == "real":
            curve = "Draw Its Values" if row.curve else "Draw as a Curve"
            looks = {curve: lambda: self._show(with_look(view, view.selected, curve=not row.curve))} | looks
        if row.curve:
            looks |= {"Taller": lambda: self._taller(1)} if row.tall < CURVE_HEIGHTS[-1] else {}
            looks |= {"Less Tall": lambda: self._taller(-1)} if row.tall > CURVE_HEIGHTS[0] else {}
        places = {"Move Up": lambda: self._shift(-1), "Move Down": lambda: self._shift(1), "Remove": lambda: self._toggle(row.signal, False)}
        return [code, ways, looks, places]

    def _pick_value(self, row: Row) -> None:
        values = values_of(row, _MOST_VALUES)
        rows = [(text, functools.partial(self._go_to_value, row.signal, value)) for text, value in values.items()]
        self.w._quick.choose(rows, f"The next time {row.signal.path} is\u2026")

    def _go_to_value(self, signal: Signal, value: str) -> None:
        after = -1 if self.view.cursor is None else self.view.cursor
        if (time := next_time_it_is(signal, value, after)) is not None:
            self._go_to_time(time)

    def _pick_color(self) -> None:
        path = self.view.rows[self.view.selected].signal.path
        self.w._quick.choose([(name, functools.partial(self._color, path, color)) for name, color in _COLORS.items()], f"The colour of {path}")

    def _color(self, path: str, color: str) -> None:
        paths = [row.signal.path for row in self.view.rows]
        if path in paths:
            self._show(with_look(self.view, paths.index(path), color=color))

    def _taller(self, by: int) -> None:
        self._show(with_height(self.view, self.view.selected, by))

    def _shift(self, by: int) -> None:
        self.view = shifted(self.view, by)
        self._rows_chosen()


def _look(row: Row) -> tuple[str, bool, str, int]:
    return row.radix, row.curve, row.color, row.tall


def _identity(each) -> tuple[str, int] | None:
    return None if each is None else (each.title, each.number)


def _said(shown) -> str:
    failed = "" if shown.ok else "failed" + (", the cursor is there" if shown.failed_at is not None else "")
    return "  ".join(filter(None, [failed, shown.note]))


def _label(each) -> str:
    return each.title if each.ok else f"{each.title}  (failed)"


def _kept(view: View, waves: Waves) -> View:
    """The same rows and cursors on the waves of another run."""
    now = {signal.path: signal for signal in waves.signals}
    rows = tuple(dataclasses.replace(row, signal=now[row.signal.path]) for row in view.rows if row.signal.path in now)
    return dataclasses.replace(view, rows=rows, selected=min(view.selected, max(len(rows) - 1, 0)))
