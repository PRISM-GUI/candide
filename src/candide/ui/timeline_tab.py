"""An agent's timeline as a tab: its plan's steps on a line as `git log --graph` draws commits, the newest on top, and
under a step clicked, the tool calls it made. It follows the agent shown in the Agents panel."""

from __future__ import annotations

import time

from candide.agents.progress import minutes
from candide.agents.timeline import TimelineRow, timeline_rows

TIMELINE_KEY = "timeline:"  # its tab among the files; no file in the workspace is named so
_COLUMNS = (("Step", 0.0), ("Began", 64.0), ("Took", 80.0))
_LABEL_COLORS = {"now": 2, "stopped": 4, "running": 2, "failed": 4}  # of the theme's wire colours: they are not tones
_TOOL = "⚙"


class TimelineTable:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self.rows: list[TimelineRow] = []

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self.rows)

    def header(self, col: int) -> str:
        return _COLUMNS[col][0]

    def column_width(self, col: int) -> float:
        return _COLUMNS[col][1]

    def align_right(self, col: int) -> bool:
        return col > 0

    def cell_text(self, row: int, col: int) -> str:
        if row >= len(self.rows):
            return ""
        each = self.rows[row]
        if col == 0:
            return _step_text(each)
        if col == 1:
            return time.strftime("%H:%M", time.localtime(each.began)) if each.began is not None else ""
        return said_took(each.took) if each.took is not None else ""

    def cell_graph(self, row: int, col: int) -> dict | None:
        if col != 0 or row >= len(self.rows):
            return None
        each = self.rows[row]
        return {
            "dot": each.lane if each.dot else -1,
            "color": each.lane,
            "hollow": each.hollow,
            "lines": [(each.lane, each.lane, span, each.lane) for span in each.spans],
            "labels": [(label, _LABEL_COLORS[label]) for label in each.labels],
        }


def _step_text(row: TimelineRow) -> str:
    if not row.dot:
        return f"    {_TOOL} {row.text}"
    return f"{row.text}  ({row.acts} tool call{'s' if row.acts > 1 else ''})" if row.acts else row.text


def said_took(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 60 else minutes(seconds)


class TimelineSide:
    """Held by the window, `w`: its tl_* fields. UI thread."""

    def __init__(self, window) -> None:
        self.w = window
        self._opened: set[str] = set()
        self._shown: int | None = None
        window.tl_rows.observe_selection(self._clicked)

    def show(self) -> None:
        self.w._open_tool_tab(TIMELINE_KEY)
        self.changed()

    def changed(self) -> None:
        """The agent shown in the Agents panel, or what it did."""
        if TIMELINE_KEY not in self.w.open_files.to_list():
            return
        view = self.w._agents.current_view()
        if view is None or view.id != self._shown:
            self._opened.clear()
            self._shown = view.id if view is not None else None
        self.w.tl_title.value = f"Timeline of {view.label}" if view is not None else "No agent is shown in the Agents panel"
        self.w.tl_table.rows = timeline_rows(view.progress, self._opened) if view is not None else []
        self.w.tl_said.value = self._said(view)
        self.w.tl_rows.refresh()

    def _said(self, view) -> str:
        if view is None:
            return ""
        if not view.progress.total:
            return "The agent keeps no plan yet: its steps show here once it does."
        began = view.progress.began
        return f"{view.progress.done} of {view.progress.total} steps done" + (f", in {minutes(time.time() - began)}" if began else "")

    def _clicked(self, rows) -> None:
        table = self.w.tl_table.rows
        if not rows or rows[0] >= len(table) or not table[rows[0]].acts:
            return
        self._opened ^= {table[rows[0]].key}
        self.w.tl_rows.selection = []  # to be clicked again
        self.changed()

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.tl_title), vb.widget(w.tl_said), vb.table(w.tl_rows, stretch=0)))
