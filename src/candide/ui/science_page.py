"""A CDF, HDF5 or NetCDF file as a tab: its variables, and the chosen one drawn, as curves or as a spectrogram."""

from __future__ import annotations

import functools
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.core import science_file
from candide.core.science_file import MissingPackage, Variable
from candide.ui.file_page import FilePage

# PRISM's plots have no legend: a curve is named with its colour in words.
_COLOURS = (
    ("blue", "#2f8fd8"), ("orange", "#e8862c"), ("green", "#3aa655"), ("red", "#d9483b"),
    ("purple", "#9467c9"), ("brown", "#9c6b52"), ("pink", "#e07ab8"), ("grey", "#8c8c8c"),
)
_COLUMNS = ("Variable", "What it is", "Unit", "Shape", "Type")
_WIDTHS = (240.0, 0.0, 130.0, 120.0, 90.0)


class SciencePage(FilePage):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        make, self.source = self._make, _VariableRows()
        self.needs = make("needs", prism.field(False))
        self.install = make("install", prism.link("Install it"))
        self.about = make("about", prism.label("", wrap=True))
        self.drawn = make("drawn", prism.field(False))
        self.plot = make("plot", prism.plot_field())
        self.table = make("table", prism.table_field(self.source))
        self.shown = ""  # the variable drawn, or asked for
        self._package = ""
        self.install.observe(lambda _clicks: self._install())
        self.table.observe_selection(self._selected)
        self.read()

    def build(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(self.note), vb.visible_if(self.needs, lambda: vb.widget(self.install)), vb.spacer())),
                vb.visible_if(self.drawn, lambda: vb.widget(self.about)),
                vb.visible_if(self.drawn, lambda: vb.canvas(self.plot)),
                vb.table(self.table, filter=True, stretch=1),
            )
        )

    def read(self) -> None:
        root = self.w.core.workspace.root
        self.later(lambda: science_file.variables(root, root / self.path), self._told)

    def _told(self, done: Future) -> None:
        error = done.exception()
        self.needs.value = isinstance(error, MissingPackage)
        if error is not None:
            self._package = error.package if isinstance(error, MissingPackage) else ""
            self.note.value = f"Not shown: {error}"
            return
        self.source.show(done.result())
        self.table.refresh()
        count = len(self.source.variables)
        self.note.value = f"{count} {'variable' if count == 1 else 'variables'}"
        kept = next((each for each in self.source.variables if each.name == self.shown and each.is_drawn), None)
        if (first := kept or self.source.first_drawn()) is not None:
            self.draw(first)

    def _install(self) -> None:
        done = self.w._run_command("python.add_package", worker=self.w.core.builder, package=self._package)
        done.add_done_callback(lambda _done: self.w._post(lambda: None if self._closed else self.read()))

    def _selected(self, rows) -> None:
        chosen = self.source.variables[rows[0]] if rows and rows[0] < len(self.source.variables) else None
        if chosen is None or chosen.name == self.shown:
            return
        if chosen.is_drawn:
            self.draw(chosen)
        else:
            self.w.status.value = f"{chosen.name} is no series of numbers: nothing to draw"

    def draw(self, variable: Variable) -> None:
        self.shown = variable.name
        root = self.w.core.workspace.root
        self.later(lambda: science_file.series(root, root / self.path, variable.name), functools.partial(self._draw, variable))

    def _draw(self, variable: Variable, done: Future) -> None:
        if variable.name != self.shown:  # another was chosen meanwhile
            return
        self.drawn.value = done.exception() is None
        if (error := done.exception()) is not None:
            self.w.status.value = f"{variable.name} is not drawn: {error}"
            return
        series = done.result()
        said = series.said
        self.plot.clear_graph()
        self.plot.clear_series()
        if hasattr(self.plot, "set_date_axis"):  # PRISM since 2026-12-25
            self.plot.set_date_axis(said["is_time"])
        y_name, y_unit = (said["y_name"], said["y_unit"]) if said["is_grid"] else (variable.name, variable.unit)
        if said["is_grid"]:
            scale = "log" if said["is_log"] else "linear"
            self.plot.set_grid(series.grid, rows=series.x, columns=series.levels, scale=scale)  # its unit is said above
        else:
            self.plot.replace_series([(series.x, curve, colour) for curve, (_word, colour) in zip(series.curves, _COLOURS)])
        self.plot.set_labels(x=_with_unit(said["x_name"] or "the row's number", said["x_unit"]), y=_with_unit(y_name, y_unit))
        self.plot.reset_view()
        self.about.value = described(variable, said)


def described(variable: Variable, said: dict) -> str:
    """What is drawn, in a line: its name, what it is, and which curve is which."""
    name = _with_unit(variable.name, variable.unit)
    parts = (f"{name}: {variable.about}" if variable.about else name, _columns(said), said["note"])
    return ". ".join(part.rstrip(".") for part in parts if part)


def _columns(said: dict) -> str:
    if said["is_grid"]:
        return f"From the bottom up: {', '.join(said['labels'])}" if any(said["labels"]) else ""
    if said["columns"] == 1:
        return ""
    return ", ".join(f"{label} ({word})" for label, (word, _colour) in zip(said["labels"], _COLOURS))


def _with_unit(name: str, unit: str) -> str:
    return f"{name} [{unit}]" if unit else name


class _VariableRows:
    """What prism.table_field reads: the data first, then the times, axes and labels."""

    def __init__(self) -> None:
        self.variables: list[Variable] = []

    def show(self, variables: list[Variable]) -> None:
        self.variables = sorted(variables, key=lambda each: (each.is_support, not each.is_drawn))

    def first_drawn(self) -> Variable | None:
        drawn = [each for each in self.variables if each.is_drawn]
        return next((each for each in drawn if each.against and not each.is_support), drawn[0] if drawn else None)

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self.variables)

    def header(self, col: int) -> str:
        return _COLUMNS[col]

    def column_width(self, col: int) -> float:
        return _WIDTHS[col]

    def align_right(self, _col: int) -> bool:
        return False

    def cell_text(self, row: int, col: int) -> str:
        if row >= len(self.variables):
            return ""
        each = self.variables[row]
        return (each.name, each.about, each.unit, " \u00d7 ".join(map(str, each.shape)), each.type)[col]
