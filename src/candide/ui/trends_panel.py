"""The Trends tab: a chart of the kept facts (builds, test runs, snapshots) picked from a list,
its plot, and its rows. Queries run on the window's command worker; results are posted back."""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable

from candide.core.core import NoWindow
from candide.core.charts import (
    BUILT_IN, FILE, MOST_BARS, Bars, Chart, ChartsError, Spans, Kind, bars, labels, layered, numeric_columns, read_charts,
    series, spans, summary, table, unit, widths,
)
from candide.core.trust import user_settings

TRENDS_KEY = "trends:"  # its tab among the files; no file in the workspace is named so
_READING = "Reading the project\u2026"
_NOTHING_KEPT = "Nothing kept yet: build the project or run its tests, then look here."
_ONE_POINT = "One run so far: a line needs two, the second starts it."


class TrendRows:
    """The table under the plot (a prism.TableSource): a query's rows, each opening something."""

    def __init__(self) -> None:
        self._titles: list[str] = []
        self._cells: list[list[str]] = []
        self._numbers: set[int] = set()
        self._widths: list[float] = []
        self._actions: list[Callable[[], None]] = []

    def show(self, rows: list[dict], actions: list[Callable[[], None]]) -> None:
        (self._titles, self._cells), self._actions = table(rows), actions
        self._widths = widths(self._cells)
        numbers = numeric_columns(rows)
        self._numbers = {index for index, name in enumerate(rows[0] if rows else {}) if name in numbers}

    def column_count(self) -> int:
        return len(self._titles)

    def row_count(self) -> int:
        return len(self._cells)

    def header(self, col: int) -> str:
        return self._titles[col]

    def align_right(self, col: int) -> bool:
        return col in self._numbers

    def column_width(self, col: int) -> float:
        """Of the first one, which takes what the others leave, the usual least."""
        return self._widths[col] if 0 < col < len(self._widths) else 0.0

    def cell_text(self, row: int, col: int) -> str:
        return self._cells[row][col]

    def activate(self, row: int) -> None:
        if 0 <= row < len(self._actions):
            self._actions[row]()


class TrendsSide:
    """Held by the window, `w`: its tr_* fields."""

    def __init__(self, window):
        self.w = window
        self._charts, self._problem = _load()
        self._shown: tuple[Chart, str | None] | None = None  # the chart and its $key
        self._listed: tuple[Chart, str | None] | None = None  # the one whose rows are in the table
        self._point_actions: list[Callable[[], None]] = []  # what a click on each point opens
        self._asked = 0  # the newest query: an older one's rows are dropped
        self._picks = 0  # of a chart by the user: what is still read for an older one is let go
        self._reading = False
        self._unread = ""  # why the shown chart's facts could not be read
        self._there: set[str] = set()  # what the project has, in the words of menus.py
        window.tr_chart.options = self.names()
        window.tr_chart.observe(self._picked)
        window.tr_back.observe(lambda _clicks: self._picked(window.tr_chart.value))
        window.tr_rows.observe_activate(window.tr_rows_source.activate)
        window.tr_plot.observe_point_click(self._open_point)
        window.tr_plot.observe_click(lambda item: self._open_point(item.index))
        self._unsubscribe = window.core.facts.observe_runs(lambda _run: window._post(self.refresh))
        window.tr_note.value = self._problem or "Pick a chart."

    def offer(self, there: set[str]) -> None:
        """Lists the charts that fit what the project has, and the shown one."""
        self._there = there
        shown = self.w.tr_chart.value
        names = [name for name in self._all() if name == shown or self._fits(name)]
        if names != list(self.w.tr_chart.options):
            self.w.tr_chart.options = names
            self.w.tr_chart.value = shown

    def start(self) -> None:
        """Shows the first chart that has something, unless one is shown."""
        if self._shown is None:
            found = self.w._runner.submit(_first_filled, self.w.core.facts, [self._charts[name] for name in self.names()])
            found.add_done_callback(lambda found: found.cancelled() or self.w._post(lambda: self._start_with(found.result())))

    def _start_with(self, name: str | None) -> None:
        if self._shown is not None:  # picked meanwhile
            return
        if name is not None:
            self._pick(name)
        else:
            self.w.tr_note.value = self._problem or _NOTHING_KEPT

    def stop(self) -> None:
        self._unsubscribe()

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.tr_chart),
                        vb.visible_if(
                            w.tr_in_detail, lambda: (vb.widget(w.tr_back), vb.widget(w.tr_title))
                        ),
                        vb.widget(w.tr_note),
                    )
                ),
                vb.visible_if(w.tr_has_plot, lambda: vb.canvas(w.tr_plot)),
                vb.table(w.tr_rows, filter=True, stretch=0),
            )
        )

    def names(self) -> list[str]:
        """The charts for what this project has."""
        return [name for name in self._all() if self._fits(name)]

    def _all(self) -> list[str]:
        return [chart.name for chart in self._charts.values() if not chart.hidden]

    def _fits(self, name: str) -> bool:
        return self._charts[name].needs in ("", *self._there)

    def show_detail(self, name: str, key: str) -> None:
        """What a double click on the row `key` of the chart `name` shows. UI thread."""
        self.w._show_trends()
        self._pick(name)
        detail = self._charts.get(self._charts[name].detail)
        if detail is not None:
            self._show(detail, key)

    def show_command(self, name: str) -> None:
        """Show one of the Trends tab's charts (trends.charts lists them)."""
        if name not in self._all():
            raise ValueError(f"no chart named {name!r}; there are: {', '.join(self.names())}")
        if not self.w._post(lambda: (self.w._show_trends(), self._pick(name))):
            raise NoWindow

    def plot_command(self, sql: str, title: str = "Query", kind: Kind = "line") -> int:
        """Plot a read-only SQL query on the facts in the Trends tab, one point a row, every number column a line; or
        "bars": one a row, its first column the name and its first number the length; or "timeline": a block a row, from
        its column `start` on, as long as its first other number. Returns the number of rows."""
        rows = self.w.core.facts.query(sql)
        start = "start" if kind == "timeline" else ""
        chart = Chart(name=title, sql=sql, kind=kind, start=start, y=tuple(name for name in numeric_columns(rows) if name != start))
        if not self.w._post(lambda: (self.w._show_trends(), self._show(chart, None))):
            raise NoWindow
        return len(rows)

    def refresh(self) -> None:
        """Reads the shown chart again: a run was kept."""
        if self._shown is not None:
            self._show(*self._shown)

    def _pick(self, name: str) -> None:
        if name not in self.w.tr_chart.options:  # asked by name: a chart for another kind of project
            self.w.tr_chart.options = [each for each in self._all() if each == name or self._fits(each)]
        if self.w.tr_chart.value == name:
            self._picked(name)
        else:
            self.w.tr_chart.value = name  # its observer shows it

    def _picked(self, name: str | None) -> None:
        if name in self._charts:
            self._read_for(self._charts[name])
            self._show(self._charts[name], None)

    def _read_for(self, chart: Chart) -> None:
        """Has what the chart draws read again: the facts kept show meanwhile."""
        self._picks += 1
        reader = self.w.core.fact_readers.get(chart.reads)
        self._reading, self._unread = reader is not None, ""
        if reader is not None:
            threading.Thread(target=self._read, args=(self._picks, reader), name="candide-facts", daemon=True).start()

    def _read(self, pick: int, reader: Callable[[], bool]) -> None:  # its own thread
        more, wrong = True, ""
        while more and pick == self._picks and not self.w._closed:
            try:
                more = reader()
            except Exception as error:  # whatever a reader runs into: the chart says it
                more, wrong = False, str(error) or type(error).__name__
            self.w._post(functools.partial(self._was_read, pick, more, wrong))

    def _was_read(self, pick: int, more: bool, wrong: str) -> None:
        if pick == self._picks:
            self._reading, self._unread = more, wrong
            self.refresh()

    def _show(self, chart: Chart, key: str | None) -> None:
        if self.w._closed:
            return
        self._shown = (chart, key)
        self._asked += 1
        parameters = None if key is None else {"key": key}
        future = self.w._runner.submit(self.w.core.facts.query, chart.sql, parameters)
        future.add_done_callback(
            functools.partial(self._answered, self._asked, chart, key)
        )

    def _answered(self, asked: int, chart: Chart, key: str | None, future) -> None:
        if not future.cancelled():
            self.w._post(lambda: self._draw(asked, chart, key, future))

    def _draw(self, asked: int, chart: Chart, key: str | None, future) -> None:
        if asked != self._asked:
            return
        w = self.w
        try:
            rows, wrong = future.result(), ""
        except Exception as error:  # a query of the user's own that DuckDB refuses
            rows, wrong = [], f"{chart.name}: {error}"
        drawn = _SHAPES[chart.kind](chart, rows)
        w.tr_title.value = key or chart.name
        # A detail, or a query no list entry stands for: Back returns to the picked chart.
        w.tr_in_detail.value = w.tr_chart.value in self._charts and chart.name != w.tr_chart.value
        one = _is_one_point(chart, rows)
        w.tr_note.value = wrong or self._unread or self._said(chart, rows)
        w.tr_has_plot.value = not one and bool(drawn.rows if isinstance(drawn, (Bars, Spans)) else drawn)
        actions = [self._action(chart, row) for row in rows]
        if key is not None:  # one file's history: the title names the file, its rows need not
            rows = [{name: value for name, value in row.items() if name != chart.open} for row in rows]
        if isinstance(drawn, (Bars, Spans)):
            self._draw_items(chart, len(rows), drawn, actions)
        elif one:  # one point is no line: an empty plot would say nothing of it
            self._point_actions = actions
            w.tr_plot.clear_graph()
        else:
            self._draw_lines(chart, rows, drawn, actions)
        self._list(chart, key, rows, actions)

    def _said(self, chart: Chart, rows: list[dict]) -> str:
        said = summary(chart, rows) if rows else "" if self._reading else chart.empty
        if _is_one_point(chart, rows):
            said = _ONE_POINT
        return "  ".join(filter(None, (said, _READING if self._reading else "")))

    def _draw_items(self, chart: Chart, count: int, shown: Bars | Spans, actions: list[Callable[[], None]]) -> None:
        plot = self.w.tr_plot
        plot.clear_series()
        if isinstance(shown, Bars):
            plot.set_bars(shown.names, shown.values, horizontal=True, unit=unit(chart))
        else:
            plot.set_spans(
                shown.starts, shown.ends, lanes=shown.lanes, labels=shown.names, lane_names=list(shown.lane_names), unit=unit(chart)
            )
        self._point_actions = [actions[row] for row in shown.rows]
        plot.set_labels(x=f"the first {MOST_BARS}" if chart.kind == "bars" and count > MOST_BARS else "", y="")
        plot.reset_view()

    def _draw_lines(self, chart: Chart, rows: list[dict], drawn, actions: list[Callable[[], None]]) -> None:
        plot = self.w.tr_plot
        plot.clear_graph()
        plot.replace_series([(xs, ys) for xs, ys in drawn])
        plot.set_point_tips([float(x) for x in range(1, len(rows) + 1)], labels(rows))
        self._point_actions = actions
        plot.set_labels(x="oldest to newest", y=", ".join(chart.y))
        plot.reset_view()

    def _open_point(self, index: int) -> None:
        if index < len(self._point_actions):
            self._point_actions[index]()

    def _list(self, chart: Chart, key: str | None, rows: list[dict], actions: list[Callable[[], None]]) -> None:
        step = -1 if chart.kind == "line" else 1  # a history: the newest on top
        if self._listed != (chart, key):
            self._listed = (chart, key)
            self.w.tr_rows.sort = None  # the user's sort was for another chart's columns
        self.w.tr_rows_source.show(rows[::step], actions[::step])
        self.w.tr_rows.refresh()

    def _action(self, chart: Chart, row: dict):
        if chart.detail in self._charts:
            return functools.partial(self._show, self._charts[chart.detail], str(next(iter(row.values()))))
        if row.get(chart.open):
            return functools.partial(self._open, row[chart.open], row.get(chart.line))
        return _nothing

    def _open(self, path: str, line: int | None = None) -> None:
        if (self.w.core.workspace.root / path).is_file():
            self.w._open(path) if line is None else self.w._go_to_line(path, line - 1)
        else:
            self.w.status.value = f"{path} is not there any more"


_SHAPES = {"line": series, "rows": series, "bars": bars, "timeline": spans}


def _first_filled(facts, charts: list[Chart]) -> str | None:
    """Of those that need no reading first."""
    return next((chart.name for chart in charts if not chart.hidden and not chart.reads and _has_rows(facts, chart)), None)


def _has_rows(facts, chart: Chart) -> bool:
    try:
        return bool(facts.query(chart.sql))
    except Exception:  # a query of the user's own that DuckDB refuses: said when it is picked
        return False


def _nothing() -> None:
    pass


def _is_one_point(chart: Chart, rows: list[dict]) -> bool:
    return chart.kind == "line" and len(rows) == 1


def _load() -> tuple[dict[str, Chart], str]:
    """The charts by name, and what is wrong with the user's own file."""
    built_in, own_file = read_charts(BUILT_IN), user_settings() / FILE
    if not own_file.is_file():
        return layered(built_in, []), ""
    try:
        return layered(built_in, read_charts(own_file)), ""
    except ChartsError as error:
        return layered(built_in, []), f"Your charts are not used: {error}"
