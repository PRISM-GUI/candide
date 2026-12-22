"""The Trends tab: a chart of the kept facts (builds, test runs, snapshots) picked from a list,
its plot, and its rows. Queries run on the window's command worker; results are posted back."""

from __future__ import annotations

import functools

from candide.core.charts import (
    BUILT_IN, FILE, Chart, ChartsError, Kind, labels, layered, numeric_columns, read_charts, series,
)
from candide.core.trust import user_settings

TRENDS_KEY = "trends:"  # its tab among the files; no file in the workspace is named so
_X_LABELS = {"line": "oldest to newest", "bars": "in the list's order", "rows": ""}
_ONE_POINT = "One run so far: the line starts with the second."


class TrendsSide:
    """Held by the window, `w`: its tr_* fields."""

    def __init__(self, window):
        self.w = window
        self._charts, self._problem = _load()
        self._shown: tuple[Chart, str | None] | None = None  # the chart and its $key
        self._asked = 0  # the newest query: an older one's rows are dropped
        window.tr_chart.options = [chart.name for chart in self._charts.values() if not chart.hidden]
        window.tr_chart.observe(self._picked)
        window.tr_back.observe(lambda _clicks: self._picked(window.tr_chart.value))
        window.tr_rows.observe_activate(window.tr_rows_source.activate)
        commands = window.core.commands
        commands.command("trends.charts")(self.names)
        commands.command("trends.show")(self.show_command)
        commands.command("trends.plot")(self.plot_command)
        self._unsubscribe = window.core.facts.observe_runs(lambda _run: window._post(self.refresh))
        window.tr_note.value = self._problem or "Pick a chart."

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
                vb.tree(w.tr_rows, detail=False, filter=True),
            )
        )

    def names(self) -> list[str]:
        """The charts trends.show can show."""
        return [chart.name for chart in self._charts.values() if not chart.hidden]

    def show_command(self, name: str) -> None:
        """Show one of the Trends tab's charts (trends.charts lists them)."""
        if name not in self.names():
            raise ValueError(f"no chart named {name!r}; there are: {', '.join(self.names())}")
        self.w._post(lambda: (self.w._show_trends(), self._pick(name)))

    def plot_command(self, sql: str, title: str = "Query", kind: Kind = "line") -> int:
        """Plot a read-only SQL query on the facts in the Trends tab, one point (or bar) a row:
        every number column is a line. Returns the number of rows."""
        rows = self.w.core.facts.query(sql)
        chart = Chart(name=title, sql=sql, kind=kind, y=numeric_columns(rows))
        self.w._post(lambda: (self.w._show_trends(), self._show(chart, None)))
        return len(rows)

    def refresh(self) -> None:
        """Reads the shown chart again: a run was kept."""
        if self._shown is not None:
            self._show(*self._shown)

    def _pick(self, name: str) -> None:
        if self.w.tr_chart.value == name:
            self._picked(name)
        else:
            self.w.tr_chart.value = name  # its observer shows it

    def _picked(self, name: str | None) -> None:
        if name in self._charts:
            self._show(self._charts[name], None)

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
        drawn = series(chart, rows)
        w.tr_title.value = key or chart.name
        # A detail, or a query no list entry stands for: Back returns to the picked chart.
        w.tr_in_detail.value = w.tr_chart.value in self._charts and chart.name != w.tr_chart.value
        w.tr_note.value = wrong or (chart.empty if not rows else _ONE_POINT if _is_one_point(chart, rows) else "")
        w.tr_has_plot.value = bool(drawn)
        self._draw_plot(chart, drawn)
        self._list(chart, rows)

    def _draw_plot(self, chart: Chart, drawn) -> None:
        plot = self.w.tr_plot
        if len(drawn) == 1:
            plot.replace_series(*drawn[0], fill=chart.kind == "bars")
        else:
            plot.replace_series([(xs, ys) for xs, ys in drawn])
        plot.set_labels(x=_X_LABELS[chart.kind], y=", ".join(chart.y))
        plot.reset_view()

    def _list(self, chart: Chart, rows: list[dict]) -> None:
        listed = rows[::-1] if chart.kind == "line" else rows  # a history: the newest on top
        self.w.tr_rows_source.show(labels(listed), [self._action(chart, row) for row in listed])
        self.w.tr_rows.refresh()

    def _action(self, chart: Chart, row: dict):
        if chart.detail in self._charts:
            return functools.partial(self._show, self._charts[chart.detail], str(next(iter(row.values()))))
        if row.get(chart.open):
            return functools.partial(self._open, row[chart.open])
        return _nothing

    def _open(self, path: str) -> None:
        if (self.w.core.workspace.root / path).is_file():
            self.w._open(path)
        else:
            self.w.status.value = f"{path} is not there any more"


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
