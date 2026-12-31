"""An agent's timeline as a tab: its plan's steps on a line as `git log --graph` draws commits, the newest on top, and
under a step clicked, the tool calls it made. It follows the agent shown in the Agents panel."""

from __future__ import annotations

import time

from candide.agents.progress import estimate, minutes, said_estimate
from candide.agents.timeline import Branch, Commit, TimelineRow, timeline_rows

TIMELINE_KEY = "timeline:"  # its tab among the files; no file in the workspace is named so
_COLUMNS = (("Step", 0.0), ("Began", 64.0), ("Took", 80.0))
_LABEL_COLORS = {"now": 2, "stopped": 4, "running": 2, "failed": 4, "blocked": 4, "asks you": 3, "waits for an agent": 3}  # of the theme's wire colours: they are not tones
_TOOL = "⚙"
_COMMITS_AGAIN = 5.0  # seconds: the commits are read again no sooner
_LAST_RUNS = "select source, seconds from runs where seconds is not null and ok order by taken desc limit 50"


def known_times(runs: list[dict]) -> dict[str, float]:
    """How long the last test run and the last build took, of the runs the facts keep, the newest first."""
    known: dict[str, float] = {}
    for run in runs:
        source = str(run["source"])
        kind = "test" if "test" in source else "build" if "build" in source else ""
        if kind:
            known.setdefault(kind, float(run["seconds"]))
    return known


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
            "lines": [
                *((each.lane, each.lane, span, each.lane) for span in each.spans),
                *((start, end, span, max(start, end)) for start, end, span in each.joins),
            ],
            "labels": [(label, _LABEL_COLORS.get(label, 1)) for label in each.labels],  # else a commit's hash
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
        self._commits: list[Commit] = []
        self._known: dict[str, float] = {}  # how long the tests and the build last took
        self._reading, self._read_at = False, 0.0
        window.tl_rows.observe_selection(self._clicked)

    def show(self) -> None:
        self.w._open_tool_tab(TIMELINE_KEY)
        self.changed()
        future = self.w._runner.submit(self.w.core.facts.query, _LAST_RUNS)
        future.add_done_callback(lambda done: self.w._post(lambda: self._known_read(done)))

    def _known_read(self, done) -> None:
        if done.exception() is None:
            self._known = known_times(done.result())
            self._draw(self.w._agents.current_view())

    def changed(self) -> None:
        """The agent shown in the Agents panel, or what it or its sub-agents did."""
        if TIMELINE_KEY not in self.w.open_files.to_list():
            return
        view = self.w._agents.current_view()
        if view is None or view.id != self._shown:
            self._opened.clear()
            self._commits, self._read_at = [], 0.0
            self._shown = view.id if view is not None else None
        self._draw(view)
        if view is not None and not self._reading and time.monotonic() - self._read_at > _COMMITS_AGAIN:
            self._reading, self._read_at = True, time.monotonic()
            self.w._agents.read_commits(view, lambda found, id=view.id: self._read(id, found))

    def _read(self, id: int, found: list[tuple[str, str, int]]) -> None:
        self._reading = False
        if id == self._shown:
            self._commits = [Commit(sha, subject, float(when)) for sha, subject, when in found]
            self._draw(self.w._agents.current_view())

    def _draw(self, view) -> None:
        w = self.w
        w.tl_title.value = f"Timeline of {view.label}" if view is not None else "No agent is shown in the Agents panel"
        if view is None:
            w.tl_table.rows = []
        else:
            branches = [Branch(f"Sub-agent {each.id}", each.progress) for each in w._agents.sub_agents(view)]
            w.tl_table.rows = timeline_rows(view.progress, self._opened, branches, self._commits)
        w.tl_said.value = self._said(view)
        w.tl_rows.refresh()

    def _said(self, view) -> str:
        if view is None:
            return ""
        if not view.progress.total:
            return "The agent keeps no plan yet: its steps show here once it does."
        now, began = time.time(), view.progress.began
        said = f"{view.progress.done} of {view.progress.total} steps done" + (f", in {minutes(now - began)}" if began else "")
        left = estimate(view.progress, now, self._known)
        return said + (f"; {said_estimate(left)}" if left is not None and left[1] > 0 else "")

    def _clicked(self, rows) -> None:
        table = self.w.tl_table.rows
        if not rows or rows[0] >= len(table) or not table[rows[0]].acts:
            return
        self._opened ^= {table[rows[0]].key}
        self.w.tl_rows.selection = []  # to be clicked again
        self._draw(self.w._agents.current_view())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.tl_title), vb.widget(w.tl_said), vb.table(w.tl_rows, stretch=0)))
