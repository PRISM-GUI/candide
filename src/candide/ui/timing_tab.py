"""How long a program takes, and whether a change made it faster, as a tab. The program is run elsewhere, many times
(plugins/timing.py); this shows what was measured, beside any time measured before."""

from __future__ import annotations

import datetime
from concurrent.futures import Future

from pydantic import TypeAdapter

from candide.core import timings
from candide.core.run_options import name_of_target, of_target
from candide.plugins.run import language_of_build

TIMING_KEY = "timing:"  # its tab among the files; no file in the workspace is named so
HOW = "The middle one of all runs, with half of what separates the slow quarter from the fast one. A difference that chance could make, or under 5%, is said to be about the same."
WHOLE = "The whole program"
COMMAND, _KEPT = "run.time", "run.timings"
_COLUMNS = ("What", "Time", "\u00b1", "Before", "Change")
_WIDTHS = (0.0, 90.0, 80.0, 90.0, 120.0)
_NONE_BEFORE = "Nothing before"
_NO_TARGETS = "The build makes no program"
_MEASURES = TypeAdapter(list[timings.Measure])


class TimingRows:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self._cells: list[tuple[str, ...]] = []

    def show(self, changes: list[timings.Change]) -> None:
        self._cells = [_cells(change) for change in changes]

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._cells)

    def header(self, col: int) -> str:
        return _COLUMNS[col]

    def column_width(self, col: int) -> float:
        return _WIDTHS[col]

    def align_right(self, col: int) -> bool:
        return 1 <= col <= 3

    def cell_text(self, row: int, col: int) -> str:
        return self._cells[row][col] if row < len(self._cells) else ""


def _cells(change: timings.Change) -> tuple[str, ...]:
    before = "" if change.before is None else timings.said_time(change.before)
    return (change.name or WHOLE, timings.said_time(change.seconds), timings.said_time(change.spread), before, timings.said_change(change))


class TimingSide:
    """Held by the window, `w`: its ti_* fields. UI thread, but where it is said."""

    def __init__(self, window):
        self.w = window
        self._program = ""  # a file's path or a target, as run_options names it
        self._running = False
        self._again = False  # another program was chosen since the run under way began
        self._measures: list[timings.Measure] = []  # of the program, the newest first
        self._by_name: dict[str, timings.Measure] = {}  # those the shown one can be compared with
        window.ti_again.observe(lambda _clicks: self._time())
        window.ti_before.observe(lambda _name: self._list())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.ti_title),
                        vb.spacer(),
                        vb.visible_if(w.ti_there, lambda: vb.hstack(lambda: (vb.widget(w.ti_beside), vb.widget(w.ti_before)))),
                        vb.widget(w.ti_again),
                    )
                ),
                vb.visible_if(w.ti_has_said, lambda: vb.widget(w.ti_said)),
                vb.visible_if(w.ti_there, lambda: vb.table(w.ti_rows, stretch=0)),
            )
        )

    def choose(self) -> None:
        """The file that is shown when it runs by itself, else a program of the build."""
        w = self.w
        if (script := self._shown_script()) is not None:
            self.time(script)
        elif w._meson.system is None:
            w.status.value = "Open the file to time first"
        elif w._meson.has_folder(self.choose):
            w._choose(w._runnable(), lambda name: self.time(of_target(name)), "Build and time which program?", _NO_TARGETS)

    def time(self, program: str) -> None:
        if program != self._program:
            self._program, self.w.ti_there.value = program, False
        self.w._open_tool_tab(TIMING_KEY)
        self._time()

    def _shown_script(self) -> str | None:
        w = self.w
        if w._path is None or w._path not in w._documents or w._path in w._library:
            return None
        language = w.core.languages.for_path(w._path)
        is_of_build = language is not None and language is language_of_build(w.core)
        return w._path if language is not None and language.run and not is_of_build else None

    def _time(self) -> None:
        if not self._program:
            return
        if self._running:  # the run under way ends here: it comes after
            self._again = True
            return
        self._running, self._again, program = True, False, self._program
        w = self.w
        w.ti_title.value = f"{_name(program)}: running it again and again\u2026"
        done = w._run_command(COMMAND, worker=w.core.builder, program=program)
        done.add_done_callback(lambda done: self._arrived(program, done))

    def _arrived(self, program: str, done: Future) -> None:  # the thread the program was run from
        said, measures = "", []
        try:
            made = done.result()
            if made["measure"] is None:
                said = made["said"]
            else:
                kept = self.w.core.commands.run(_KEPT, program=program)
                measures = _MEASURES.validate_python(kept or [made["measure"]])
        except Exception as error:
            said = str(error)
        self.w._post(lambda: self._show(program, measures, said))

    def _show(self, program: str, measures: list[timings.Measure], said: str) -> None:
        w, self._running = self.w, False
        if program == self._program:
            w.ti_said.value, w.ti_has_said.value = said, bool(said)
            if measures:
                self._measures = measures
                self._by_name = {_told(measure): measure for measure in reversed(measures[1:])}
                names = list(reversed(self._by_name))
                w.ti_before.options = names or [_NONE_BEFORE]
                w.ti_before.value = names[0] if names else _NONE_BEFORE
                w.ti_there.value = True
                self._list()
                whole = timings.compared(measures[0], self._chosen())[0]
                change = timings.said_change(whole)
                w.status.value = f"{_name(program)} takes {timings.said_time(whole.seconds)}" + (f": {change}" if change else "")
            else:
                w.ti_title.value = w.status.value = f"{_name(program)}: not timed"
                w.ti_there.value = False
        if self._again and self._is_open():
            self._time()

    def _is_open(self) -> bool:
        return TIMING_KEY in self.w.open_files.to_list()

    def _chosen(self) -> timings.Measure | None:
        return self._by_name.get(self.w.ti_before.value)

    def _list(self) -> None:
        if not self._measures:
            return
        w, now = self.w, self._measures[0]
        w.ti_title.value = f"{_name(now.program)}, {len(now.parts[0].seconds)} runs"
        w.ti_rows_source.show(timings.compared(now, self._chosen()))
        w.ti_rows.refresh()


def _name(program: str) -> str:
    return name_of_target(program) or program


def _told(measure: timings.Measure) -> str:
    """ "14:02 at 3f2a1b9c with changes"."""
    when = datetime.datetime.fromisoformat(measure.when)
    day = "" if when.date() == datetime.date.today() else f"{when.date().isoformat()} "
    at = f" at {measure.commit}{' with changes' if measure.is_changed else ''}" if measure.commit else ""
    return f"{day}{when:%H:%M:%S}{at}"
