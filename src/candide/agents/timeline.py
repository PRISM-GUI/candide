"""An agent's progress as the rows of a timeline drawn like `git log --graph`: the newest on top, each step of its plan a
dot on its line (hollow for one to come), and under a step opened, the tool calls it made. The sub-agents it leads are
branches: off its line where they were started, back into it where they returned. Its commits are nodes on its line.
Pure: rows out of Progress."""

from __future__ import annotations

from dataclasses import dataclass, replace

from candide.agents.progress import RUNNING, Act, Done, Progress, Step


@dataclass(frozen=True)
class Branch:
    """A sub-agent, as its leader's timeline shows it."""

    name: str  # "Sub-agent 3"
    progress: Progress


@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    time: float


@dataclass(frozen=True)
class TimelineRow:
    key: str  # "step:2", "act:<id>", "commit:<sha>"
    text: str
    lane: int = 0  # the agent's own, then one for each sub-agent
    dot: bool = True  # none for a tool call
    hollow: bool = False  # a step to come
    labels: tuple[str, ...] = ()
    began: float | None = None
    took: float | None = None
    acts: int = 0  # the tool calls under a step, shown or not
    depth: int = 0  # 1: a tool call under its step, which folds it
    under: str = ""  # that step's key
    spans: tuple[str, ...] = ()  # of its lane across the row: "through", "above" or "below" its dot
    joins: tuple[tuple[int, int, str], ...] = ()  # the other lanes across it, then the bends of a branch: (from, to, span)


@dataclass(frozen=True)
class _Group:
    """Rows that stay together, where their time puts them: a step and its tool calls."""

    when: tuple  # sorted from the newest: (rank, time, order)
    rows: list[TimelineRow]


_TO_COME, _TIMED, _UNTIMED, _LAST = 3, 2, 1, 0  # ranks, from the top
_STATES = {"waiting_user": "asks you", "waiting_agent": "waits for an agent", "blocked": "blocked"}  # as agents report them


def timeline_rows(
    progress: Progress, opened: set[str], branches: list[Branch] = (), commits: list[Commit] = ()
) -> list[TimelineRow]:
    """Every step's tool calls are rows under it, which the table folds. `opened`: the keys of the steps whose
    calls are unfolded, for the lines drawn beside them."""
    groups = _steps(progress, 0, to_come=True)
    groups += [_Group((_TIMED, each.time, 0), [_commit_row(each)]) for each in commits]
    groups += [_Group((_TIMED, each.time, 0), [_done_row(each)]) for each in progress.milestones if not (each.what.is_commit and commits)]
    for lane, branch in enumerate(branches, start=1):
        groups += _branch(branch, lane)
    groups.append(_Group((_LAST, 0, 0), [_act_row(act, 0) for act in reversed(progress.loose)]))
    ordered = [row for group in sorted(groups, key=lambda group: group.when, reverse=True) for row in group.rows]
    return _drawn(ordered, {at for at, row in enumerate(ordered) if row.under and row.under not in opened})


def _steps(progress: Progress, lane: int, to_come: bool) -> list[_Group]:
    groups = []
    for at, step in enumerate(progress.steps):
        if step.status == "pending" and not to_come:
            continue
        row = _step_row(at, step, lane)
        groups.append(_Group(_when(step, at), [row, *(_act_row(act, lane, under=row.key) for act in reversed(step.acts))]))
    return groups


def _when(step: Step, at: int) -> tuple:
    if step.status == "pending":
        return (_TO_COME, 0, at)
    if step.began is None:
        return (_UNTIMED, 0, at)  # a conversation read again: in the plan's order
    return (_TIMED, step.began, at)


def _branch(branch: Branch, lane: int) -> list[_Group]:
    progress = branch.progress
    started = TimelineRow(f"started:{lane}", f"{branch.name} started", lane, began=progress.led)
    groups = [_Group(_at(progress.led, -1), [started]), *_steps(progress, lane, to_come=False)]
    if progress.rested is not None:
        returned = TimelineRow(f"returned:{lane}", f"{branch.name} returned", lane, began=progress.rested)
        groups.append(_Group(_at(progress.rested, 1 << 20), [returned]))
    return groups


def _at(time: float | None, order: int) -> tuple:
    return (_TIMED, time, order) if time is not None else (_UNTIMED, 0, order)


def _step_row(at: int, step: Step, lane: int) -> TimelineRow:
    labels = {"in_progress": (_STATES.get(step.state, "now"),), "stopped": ("stopped",)}.get(step.status, ())
    key = f"step:{at}" if lane == 0 else f"step{lane}:{at}"
    text = f"{step.text}: {step.doing}" if step.doing else step.text
    return TimelineRow(key, text, lane, hollow=step.status == "pending", labels=labels, began=step.began, took=step.took, acts=len(step.acts))


def _act_row(act: Act, lane: int, under: str = "") -> TimelineRow:
    labels = ("running",) if act.status in RUNNING else ("failed",) if act.status == "failed" else ()
    took = act.ended - act.began if act.began is not None and act.ended is not None else None
    return TimelineRow(f"act:{act.id}", act.title, lane, dot=False, labels=labels, began=act.began, took=took, depth=1 if under else 0, under=under)


def _done_row(done: Done) -> TimelineRow:
    return TimelineRow(f"done:{done.time}", done.what.text, labels=("failed",) if done.what.failed else (), began=done.time)


def _commit_row(commit: Commit) -> TimelineRow:
    return TimelineRow(f"commit:{commit.sha}", commit.subject, labels=(commit.sha[:7],), began=commit.time)


def _drawn(rows: list[TimelineRow], folded: set[int] = frozenset()) -> list[TimelineRow]:
    """Each lane's line from its top row to its bottom one; a branch bends off the agent's line where it started, and
    back into it where it returned, when that line is there. `folded`: rows a table leaves out, which end no line."""
    lanes = sorted({row.lane for row in rows})
    shown = [at for at in range(len(rows)) if at not in folded]
    edges = {lane: _edges([at for at in shown if rows[at].lane == lane]) for lane in lanes}  # edge e: rows e, e+1
    mine = [at for at in shown if rows[at].lane == 0]
    bends: dict[int, tuple[int, int, str]] = {}
    for at, row in enumerate(rows):
        if row.key.startswith("started:") and (below := [each for each in mine if each > at]):
            edges[0] |= set(range(at, below[0]))
            bends[at] = (row.lane, 0, "below")
        elif row.key.startswith("returned:") and (above := [each for each in mine if each < at]):
            edges[0] |= set(range(above[-1], at))
            bends[at] = (0, row.lane, "above")
    return [_lines(at, row, edges, bends.get(at)) for at, row in enumerate(rows)]


def _edges(rows: list[int]) -> set[int]:
    return set(range(rows[0], rows[-1])) if rows else set()


def _lines(at: int, row: TimelineRow, edges: dict[int, set[int]], bend: tuple[int, int, str] | None) -> TimelineRow:
    up, down = at - 1 in edges[row.lane], at in edges[row.lane]
    spans = ("through",) if up and down else (*(("above",) if up else ()), *(("below",) if down else ()))
    through = tuple((lane, lane, "through") for lane in sorted(edges) if lane != row.lane and at - 1 in edges[lane] and at in edges[lane])
    return replace(row, spans=spans, joins=through + ((bend,) if bend else ()))
