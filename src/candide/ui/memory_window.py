"""The Variables panel: what the kernel of the script or the notebook in front has in memory, read again after each cell. One of them opens as a table
with its plot, in a tab. Held by the window, `w`; its fields are `me_*`. UI thread, but where it is said."""

from __future__ import annotations

import concurrent.futures
import pathlib
import time

from candide.core import kernel_variables
from candide.core.kernel_variables import Variable
from candide.core.notebook_session import Session
from candide.ui import hints, panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.script_results import CONSOLE, name_of

PANEL = "variables"
_COLUMNS = (("Name", 130), ("Type", 100), ("Size", 100), ("Value", 420))
_OPEN, _COPY, _COPY_VALUE = "Open as a Table", "Copy Name", "Copy Value"
_PATIENCE = 120  # seconds: writing a large table
_TURN = 0.2


class VariableTable:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self.variables: list[Variable] = []

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self.variables)

    def header(self, col: int) -> str:
        return _COLUMNS[col][0]

    def column_width(self, col: int) -> float:
        return _COLUMNS[col][1]

    def cell_text(self, row: int, col: int) -> str:
        return self.variables[row][col] if row < len(self.variables) else ""


class MemorySide:
    def __init__(self, window):
        self.w = w = window
        self._path = ""  # the script or the notebook whose variables are listed
        self._listed: tuple[int, int] | None = None  # the kernel, and how many cells it had run
        w.me_rows.observe_activate(lambda row, *_: self._open(row))
        w.me_menu.on_open(self._menu)
        w.me_menu.on_choice(self._chosen)
        w.core.panels.add(PANEL, "Variables", self.build, area="bottom", icon=panel_icons.VARIABLES)
        w.core.panels.hold_back(PANEL)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.me_said), vb.table(w.me_rows, filter=True, stretch=3), vb.when_empty(hints.VARIABLES), vb.context_menu(w.me_menu)))

    def session_of(self, path: str) -> Session | None:
        return self.w._scripts.session_of(path) or self.w._notebooks.session_of(path)

    # What makes it read again

    def shown(self, path: str) -> None:
        """Another tab is in front: that of a table leaves the list as it is."""
        if path != self._path and self.session_of(path) is not None:
            self._path, self._listed = path, None
            self._refresh()

    def changed(self, path: str) -> None:
        """Its kernel started, ended, or ran a cell."""
        session = self.session_of(path)
        if session is None:
            return
        if session.alive:
            self.w.let_in_panel(PANEL)
        if path in (self.w.current_file.value, CONSOLE) or not self._path:
            self._path = path
        if path == self._path:
            self._refresh()

    def closed(self, path: str) -> None:
        if path == self._path:
            self._path, self._listed = "", None
            self._show([], "")

    def _refresh(self) -> None:
        session = self.session_of(self._path)
        if session is None or not session.alive or not session.ready:
            self._listed = None
            self._show([], "")
            return
        now = (session.turn, session.ran)
        if now == self._listed or session.busy:
            return
        self._listed, path = now, self._path
        self._then(session.ask(kernel_variables.ALL), lambda done: self._answered(path, now, done))
        self.w._file_pages.ran(path)

    def _then(self, future: concurrent.futures.Future, act) -> None:
        future.add_done_callback(lambda done: self.w._post(lambda: act(done)))

    def _answered(self, path: str, listed: tuple[int, int], done: concurrent.futures.Future) -> None:
        if (path, listed) != (self._path, self._listed):
            return
        error = done.exception()
        self._show([] if error else kernel_variables.read(done.result()), f"Not known: {error}" if error else f"In the memory of {name_of(path)}")

    def _show(self, variables: list[Variable], said: str) -> None:
        if variables != self.w.me_source.variables:
            self.w.me_source.variables = variables
            self.w.me_rows.refresh()
        self.w.me_said.value = said

    # One of them

    def _menu(self) -> list[str] | None:
        variable = self._selected()
        return None if variable is None else [*([_OPEN, "-"] if variable.opens else []), _COPY, _COPY_VALUE]

    def _selected(self) -> Variable | None:
        rows = self.w.me_rows.selection
        return self._at(rows[0]) if rows else None

    def _at(self, row: int) -> Variable | None:
        variables = self.w.me_source.variables
        return variables[row] if row < len(variables) else None

    def _chosen(self, label: str) -> None:
        variable = self._selected()
        if variable is None:
            return
        if label == _OPEN:
            self._open(self.w.me_rows.selection[0])
        else:
            copy_text(variable.name if label == _COPY else variable.value)

    def _open(self, row: int) -> None:
        variable = self._at(row)
        if variable is None:
            return
        if variable.opens:
            self.w._file_pages.open_variable(self._path, variable.name)
        else:
            self.w.status.value = f"{variable.name} = {variable.value}" if variable.value else f"{variable.name} is a {variable.type}: it has no rows"

    def write(self, path: str, name: str, out: pathlib.Path) -> str:
        """Writes a variable of the kernel of `path` as a CSV file; what is to be said of it. Waits for the kernel: not for the UI thread."""
        answer: concurrent.futures.Future[str] = concurrent.futures.Future()
        self.w._post(lambda: self._ask_written(path, name, out, answer))
        end = time.monotonic() + _PATIENCE
        while not self.w._closed and time.monotonic() < end:
            if concurrent.futures.wait([answer], _TURN).done:
                return kernel_variables.written_said(answer.result())
        raise RuntimeError("the kernel does not answer")

    def _ask_written(self, path: str, name: str, out: pathlib.Path, answer: concurrent.futures.Future) -> None:
        session = self.session_of(path)
        if session is None or not session.alive:
            answer.set_exception(RuntimeError(f"the kernel of {name_of(path)} has ended"))
        elif session.busy:
            answer.set_exception(RuntimeError("a cell runs: it is read once that has ended"))
        else:
            session.ask(kernel_variables.written(name, out)).add_done_callback(lambda done: _pass_on(done, answer))


def _pass_on(done: concurrent.futures.Future, answer: concurrent.futures.Future) -> None:
    if (error := done.exception()) is not None:
        answer.set_exception(error)
    else:
        answer.set_result(done.result())
