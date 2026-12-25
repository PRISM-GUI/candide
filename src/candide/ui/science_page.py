"""A CDF, HDF5, NetCDF or FITS file as a tab: its variables, and the chosen ones drawn, as curves or as spectrograms."""

from __future__ import annotations

import functools
from concurrent.futures import Future, ThreadPoolExecutor
from typing import NamedTuple

import prism

from candide.core import science_file
from candide.core.science_file import MissingPackage, ScienceError, Series, Variable
from candide.ui.file_page import FilePage

_COLOURS = ("#2f8fd8", "#e8862c", "#3aa655", "#d9483b", "#9467c9", "#9c6b52", "#e07ab8", "#8c8c8c")
_COLUMNS = ("Variable", "What it is", "Unit", "Shape", "Type")
_WIDTHS = (240.0, 0.0, 130.0, 120.0, 90.0)
_MOST_PLOTS = 4
_MOST_PICKS = 3  # axes beside the two that are drawn
_MEAN = "mean"


class Drawn(NamedTuple):
    variable: Variable
    series: Series

    def x_kind(self) -> tuple:
        said = self.series.said
        return said["is_time"], "" if said["is_time"] else said["x_name"]


class _Plot:
    """One of the plots of the page, and the line above it."""

    def __init__(self, make, number: int):
        self.about = make(f"about_{number}", prism.label("", wrap=True))
        self.drawn = make(f"drawn_{number}", prism.field(False))
        self.plot = make(f"plot_{number}", prism.plot_field())

    def build(self, vb) -> None:
        vb.visible_if(self.drawn, lambda: vb.widget(self.about))
        vb.visible_if(self.drawn, lambda: vb.canvas(self.plot))

    def show(self, together: list[Drawn], is_small: bool = False) -> None:
        """`is_small`: one of several, short of room for its labels."""
        self.plot.clear_graph()
        first, said = together[0], together[0].series.said
        self.plot.set_date_axis(said["is_time"])
        self.plot.set_log10_axes(y=said["is_grid"] and said["y_log"])
        if said["is_grid"]:
            colours = "log10" if said["is_log"] else "linear"  # its unit is said above
            self.plot.set_grid(first.series.grid, rows=first.series.x, columns=first.series.levels, scale=colours)
            curves = []
        else:
            curves = [(each.series.x, curve) for each in together for curve in each.series.curves]
        names = _curve_names(together)
        self.plot.replace_series([(x, y, colour, name) for (x, y), colour, name in zip(curves, _COLOURS, names)])
        self.plot.set_labels(x=_with_unit(said["x_name"] or "the row's number", said["x_unit"]), y=_y_label(together, is_small))
        self.plot.reset_view()
        self.about.value = described(together)
        self.drawn.value = True


class SciencePage(FilePage):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        make, self.source = self._make, _VariableRows()
        self.needs = make("needs", prism.field(False))
        self.install = make("install", prism.link("Install it"))
        self.has_facts = make("has_facts", prism.field(False))
        self.facts_open = make("facts_open", prism.expander("About the file"))
        self.facts = window.new_document("")
        self.plots = [_Plot(make, each) for each in range(_MOST_PLOTS)]
        self.picks = _Picks(make, self._picked)
        self.table = make("table", prism.table_field(self.source))
        self.shown: list[str] = []  # the variables drawn, or asked for
        self._package = ""
        self.install.observe(lambda _clicks: self._install())
        self.table.observe_selection(self._selected)
        self.read()

    def build(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(self.note), vb.visible_if(self.needs, lambda: vb.widget(self.install)), vb.spacer())),
                vb.visible_if(self.has_facts, lambda: vb.section(self.facts_open, lambda inner: inner.text_view(self.facts, rows=9))),
                self.picks.build(vb),
                *[plot.build(vb) for plot in self.plots],
                vb.table(self.table, filter=True, stretch=1),
            )
        )

    def read(self) -> None:
        root = self.w.core.workspace.root
        self.later(lambda: science_file.contents(root, root / self.path), self._told)

    def _told(self, done: Future) -> None:
        error = done.exception()
        self.needs.value = isinstance(error, MissingPackage)
        if error is not None:
            self._package = error.package if isinstance(error, MissingPackage) else ""
            self.note.value = f"Not shown: {error}"
            return
        told = done.result()
        self.facts.set_text("\n".join(f"{name}: {value}" for name, value in told.about.items() if value))
        self.has_facts.value = any(told.about.values())
        self.source.show(told.variables)
        self.table.refresh()
        count = len(self.source.variables)
        hint = ". Ctrl+click: several together" if sum(each.is_drawn for each in self.source.variables) > 1 else ""
        self.note.value = f"{count} {'variable' if count == 1 else 'variables'}{hint}"
        first = self.source.first_drawn()
        if chosen := [each for each in self.source.variables if each.name in self.shown and each.is_drawn] or ([first] if first else []):
            self.draw(chosen)

    def _install(self) -> None:
        done = self.w._run_command("python.add_package", worker=self.w.core.builder, package=self._package)
        done.add_done_callback(lambda _done: self.w._post(lambda: None if self._closed else self.read()))

    def _selected(self, rows) -> None:
        chosen = [self.source.variables[row] for row in rows if row < len(self.source.variables)]
        drawn = [each for each in chosen if each.is_drawn]
        if chosen and not drawn:
            self.w.status.value = f"{chosen[0].name} is no series of numbers: nothing to draw"
        elif drawn and [each.name for each in drawn] != self.shown:
            self.draw(drawn)

    def _picked(self, name: str) -> None:
        self.draw([each for each in self.source.variables if each.name == name])

    def draw(self, variables: list[Variable]) -> None:
        self.shown = [each.name for each in variables]
        root, picked = self.w.core.workspace.root, dict(self.picks.by_name)
        self.later(
            lambda: [_read(root, root / self.path, each, picked.get(each.name)) for each in variables[: len(_COLOURS)]],
            functools.partial(self._draw, self.shown),
        )

    def _draw(self, names: list[str], done: Future) -> None:
        if names != self.shown:  # others were chosen meanwhile
            return
        read = done.result()
        drawn = [each for each in read if isinstance(each, Drawn)]
        together = grouped(drawn)
        left_out = [each for each in read if isinstance(each, str)]
        if len(together) > _MOST_PLOTS or len(names) > len(read):
            left_out.append(f"no more than {_MOST_PLOTS} plots of {len(_COLOURS)} variables are drawn together")
        if left_out:
            self.w.status.value = "; ".join(left_out)
        for plot, each in zip(self.plots, together):
            plot.show(each, is_small=len(together) > 1)
        for plot in self.plots[len(together) :]:
            plot.drawn.value = False
        self._link(together[:_MOST_PLOTS])
        self.picks.show(drawn[0] if len(names) == len(drawn) == 1 else None)


    def _link(self, together: list[list[Drawn]]) -> None:
        """The plots over a time move together, and their axes are one below the other."""
        for plot in self.plots:
            plot.plot.link()
        over_time = [plot.plot for plot, each in zip(self.plots, together) if each[0].series.said["is_time"]]
        if len(over_time) > 1:
            over_time[0].link(*over_time[1:])


class _Picks:
    """How a variable with more than two axes is drawn: which goes across, which up, and where the others are cut."""

    def __init__(self, make, changed):
        self.by_name: dict[str, dict] = {}  # what was picked, by variable
        self._changed, self._name, self._axes, self._now = changed, "", [], {}
        self.there = make("picks", prism.field(False))
        self.says = [make(f"pick_says_{word}", prism.label(word)) for word in ("Across", "up")]
        self.along = make("pick_along", prism.choice([_MEAN], _MEAN))
        self.up = make("pick_up", prism.choice([_MEAN], _MEAN))
        self.others = [
            (make(f"pick_there_{n}", prism.field(False)), make(f"pick_name_{n}", prism.label("")), make(f"pick_{n}", prism.choice([_MEAN], _MEAN)))
            for n in range(_MOST_PICKS)
        ]
        for choice in (self.along, self.up, *(choice for _there, _name, choice in self.others)):
            choice.observe(lambda _value: self._chosen())

    def build(self, vb) -> None:
        def row() -> None:
            for word, choice in zip(self.says, (self.along, self.up)):
                vb.widget(word)
                vb.widget(choice)
            for there, name, choice in self.others:
                vb.visible_if(there, lambda name=name, choice=choice: vb.hstack(name, choice))
            vb.spacer()

        vb.visible_if(self.there, lambda: vb.hstack(row))

    def show(self, drawn: Drawn | None) -> None:
        self._name, self._axes = "", []
        self.there.value = bool(drawn and drawn.series.said["axes"])
        if not self.there.value:
            return
        said = drawn.series.said
        names = _apart([axis["name"] for axis in said["axes"]])
        for choice, number in ((self.along, said["along"]), (self.up, said["up"])):
            choice.options = names
            choice.value = names[number]
        rest = sorted(said["at"].items(), key=lambda each: int(each[0]))
        for n, (there, name, choice) in enumerate(self.others):
            there.value = n < len(rest)
            if there.value:
                axis, index = rest[n]
                cells = said["axes"][int(axis)]["cells"]
                name.value = names[int(axis)]
                choice.options = [_MEAN, *(cell[1] for cell in cells)]
                choice.value = next((label for at, label in cells if at == index), _MEAN)
        self._name, self._axes = drawn.variable.name, [{**axis, "name": name} for axis, name in zip(said["axes"], names)]
        self._now = self._asked()

    def _chosen(self) -> None:
        if not self._name or (asked := self._asked()) == self._now:
            return
        if asked["along"] == asked["up"]:  # the two change places
            old = self._now
            asked["along"], asked["up"] = (asked["along"], old["along"]) if asked["along"] != old["along"] else (old["up"], asked["up"])
        self._now = self.by_name[self._name] = asked
        self._changed(self._name)

    def _asked(self) -> dict:
        numbers = {axis["name"]: number for number, axis in enumerate(self._axes)}
        at = {}
        for there, name, choice in self.others:
            if there.value and name.value in numbers:
                number = numbers[name.value]
                at[str(number)] = next((cell[0] for cell in self._axes[number]["cells"] if cell[1] == choice.value), None)
        return {"along": numbers.get(self.along.value), "up": numbers.get(self.up.value), "at": at}


def _read(root, path, variable: Variable, picked: dict | None) -> Drawn | str:
    """What is drawn, or why it is not. For a worker thread."""
    try:
        return Drawn(variable, science_file.series(root, path, variable.name, picked))
    except ScienceError as error:
        return f"{variable.name} is not drawn: {error}"


def grouped(drawn: list[Drawn]) -> list[list[Drawn]]:
    """Curves of one unit share a plot while there are colours for them; each other has its own."""
    plots: list[list[Drawn]] = []
    for each in drawn:
        fits = (
            plot for plot in plots
            if not each.series.said["is_grid"] and not plot[0].series.said["is_grid"] and each.variable.unit and each.variable.unit == plot[0].variable.unit
            and each.x_kind() == plot[0].x_kind() and sum(len(other.series.curves) for other in [*plot, each]) <= len(_COLOURS)
        )
        if (plot := next(fits, None)) is not None:
            plot.append(each)
        else:
            plots.append([each])
    return plots


def described(together: list[Drawn]) -> str:
    """What is drawn, in a line: its name and what it is. The plot's legend says which curve is which."""
    return ". ".join(_said_of(each) for each in together)


def _said_of(drawn: Drawn) -> str:
    variable, said = drawn.variable, drawn.series.said
    name = _with_unit(variable.name, variable.unit)
    rows = f"From the bottom up: {', '.join(said['labels'])}" if said["is_grid"] and any(said["labels"]) and not said["y_name"] else ""
    parts = (f"{name}: {variable.about}" if variable.about else name, rows, said["note"])
    return ". ".join(part.rstrip(".") for part in parts if part)


def _curve_names(together: list[Drawn]) -> list[str]:
    """What the legend says of each curve; one alone is named above the plot already."""
    several = len(together) > 1
    names = [_curve_name(each.variable.name, label, several) for each in together for label in each.series.said["labels"]]
    return names if len(names) > 1 else [""] * len(names)


def _curve_name(variable: str, label: str, several: bool) -> str:
    return f"{variable} {label}" if several and label else label or variable


def _y_label(together: list[Drawn], is_small: bool) -> str:
    """Several names, or a small plot: the unit alone, the names are in the line above."""
    variable, said = together[0].variable, together[0].series.said
    name, unit = (said["y_name"], said["y_unit"]) if said["is_grid"] else (variable.name, variable.unit)
    return unit or name if is_small or len(together) > 1 else _with_unit(name, unit)


def _apart(names: list[str]) -> list[str]:
    """The names, a second one of the same with its axis."""
    return [name if name not in names[:number] else f"{name} (axis {number + 1})" for number, name in enumerate(names)]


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
