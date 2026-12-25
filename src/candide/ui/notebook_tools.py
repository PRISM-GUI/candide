"""What an agent can ask of a notebook: to read its cells, to change one, to run some. It works on the notebook of the
user's window, with its unsaved edits, and opens it when it is not. A command runs on any thread."""

from __future__ import annotations

import time
from typing import Literal

from candide.core import notebook as nb
from candide.core.trust import Trust
from candide.ui import notebook_page
from candide.ui.window_tools import WindowTools

_MOST_CELLS = 50
_MOST_TEXT = 6000  # characters of a source or a result
_MOST_SECONDS = 600
_OPEN_SECONDS = 20
_PAUSE = 0.05


class NotebookTools:
    """Held by the window, `w`."""

    def __init__(self, window):
        self.w = window
        self._ask = WindowTools(window)._read

    def cells(self, path: str, first: int = 1, count: int = 20) -> dict:
        """Cells of a Jupyter notebook of the project, from number `first`: source, results as text (a picture is only
        named), number of the run. Shorter than reading the .ipynb file, and with the user's unsaved edits."""
        tab = self._tab(path)

        def read() -> dict:
            cells = tab.book.cells
            shown = range(max(first, 1) - 1, min(len(cells), max(first, 1) - 1 + min(max(count, 1), _MOST_CELLS)))
            return {"cells": len(cells), "kernel": self._kernel(tab), "shown": [self._said(tab, at) for at in shown]}

        return self._ask(read)

    def edit(
        self, path: str, cell: str, source: str = "", action: Literal["replace", "above", "below", "delete"] = "replace",
        kind: Literal["", "code", "markdown"] = "",
    ) -> str:
        """Change a notebook in the user's window: `cell` is an id or a number, as notebook.cells gives them. "above" and
        "below" add a cell of `kind` (code when not said) there. The user sees it, and saves it."""
        tab = self._tab(path)
        return self._ask(lambda: self._edit(tab, self._at(tab, cell), source, action, kind))

    def run(self, path: str, cells: list[str] | None = None, wait: int = 60) -> dict:
        """Run cells of a notebook, by id or number (none given: all of them), in the kernel the user sees, and give
        their results after at most `wait` seconds. An error stops those that follow."""
        if not Trust().trusts(self.w.core.workspace.root):
            raise ValueError("a notebook runs programs: the user must trust this folder first")
        tab = self._tab(path)
        side = self.w._notebooks

        def start() -> list[dict]:
            tab.at_hand = False
            wanted = [tab.book.cells[self._at(tab, cell)] for cell in cells] if cells else list(tab.book.cells)
            if why := side.run(tab, wanted):
                raise ValueError(why)
            return [cell for cell in wanted if cell["cell_type"] == "code"]

        ran = self._ask(start)
        self._wait(lambda: not tab.session.busy or tab.session.question is not None, min(max(wait, 0), _MOST_SECONDS))
        return self._ask(lambda: self._results(tab, ran))

    def _tab(self, path: str):
        """The notebook, read. ValueError when there is none."""
        w, side = self.w, self.w._notebooks
        key = self._ask(lambda: side.named(path))
        if key is None:
            raise ValueError(f"no notebook {path} in the project")
        if self._ask(lambda: side.read_tab(key)) is None:
            self._ask(lambda: w._open(key, focus=False))
            self._wait(lambda: side.read_tab(key) is not None or not side.has(key), _OPEN_SECONDS)
        if (tab := self._ask(lambda: side.read_tab(key))) is None:
            raise ValueError(f"{path} cannot be read as a notebook")
        return tab

    def _wait(self, reached, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not reached() and time.monotonic() < end:
            time.sleep(_PAUSE)

    def _at(self, tab, cell: str) -> int:
        cells = tab.book.cells
        for at, each in enumerate(cells):
            if each.get("id") == cell:
                return at
        if cell.isdecimal() and 0 < int(cell) <= len(cells):
            return int(cell) - 1
        raise ValueError(f"no cell {cell!r}: there are {len(cells)}")

    def _edit(self, tab, at: int, source: str, action: str, kind: str) -> str:
        side, old = self.w._notebooks, tab.book.cells[at]
        if action == "delete":
            side.remove(tab, at)
            return f"cell {at + 1} is deleted, {len(tab.book.cells)} left"
        if action == "replace":
            side.replace(tab, at, source, kind or old["cell_type"])
            return f"cell {at + 1} is changed"
        place = at + (action == "below")
        side.add(tab, place, nb.new_cell(tab.book, kind or "code", source))
        return f"cell {place + 1} is new, {len(tab.book.cells)} in all"

    def _results(self, tab, ran: list[dict]) -> dict:
        places = [at for cell in ran if (at := tab.book.index(cell)) is not None]
        why = f"the project's Python has no {tab.session.missing}" if tab.session.missing else tab.session.trouble
        return {"kernel": why or self._kernel(tab), "ran": [self._said(tab, at, source=False) for at in places[:_MOST_CELLS]]}

    def _kernel(self, tab) -> str:
        session = tab.session
        if session.question is not None:
            return f"waits for the user to answer in the window: {session.question.prompt}"
        return "not started" if not session.alive else "running" if session.busy else "idle"

    def _said(self, tab, at: int, source: bool = True) -> dict:
        cell = tab.book.cells[at]
        said = {"cell": at + 1, "id": str(cell.get("id", "")), "kind": cell["cell_type"]}
        if source:
            said["source"] = _cut(nb.source_of(cell))
        if cell["cell_type"] != "code":
            return said
        session = tab.session
        state = "running" if cell is session.running else "waiting" if any(cell is each for each in session.waiting) else ""
        return said | {"run": state or cell.get("execution_count"), "results": [_cut(notebook_page.as_text(each)) for each in nb.outputs_of(cell)[:_MOST_CELLS]]}


def _cut(text: str) -> str:
    left = len(text) - _MOST_TEXT
    return text if left <= 0 else f"{text[: _MOST_TEXT // 2]}\n[\u2026 {left} characters more \u2026]\n{text[-_MOST_TEXT // 2 :]}"
