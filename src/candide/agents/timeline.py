"""An agent's progress as the rows of a timeline drawn like `git log --graph`: the newest on top, each step of its plan a
dot on its line (hollow for one to come), and under a step opened, the tool calls it made. Pure: rows out of a Progress."""

from __future__ import annotations

from dataclasses import dataclass

from candide.agents.progress import RUNNING, Act, Progress, Step


@dataclass(frozen=True)
class TimelineRow:
    key: str  # "step:2", "act:<id>"
    text: str
    lane: int = 0
    dot: bool = True  # a step's; a tool call has none
    hollow: bool = False  # a step to come
    labels: tuple[str, ...] = ()
    began: float | None = None
    took: float | None = None
    acts: int = 0  # the tool calls under a step, shown or not
    spans: tuple[str, ...] = ()  # of its lane across the row: "through", "above" or "below" its dot


def timeline_rows(progress: Progress, opened: set[str]) -> list[TimelineRow]:
    """`opened`: the keys of the steps whose tool calls show."""
    rows: list[TimelineRow] = []
    for at, step in _newest_first(progress.steps):
        row = _step_row(at, step)
        rows.append(row)
        if row.key in opened:
            rows += [_act_row(act) for act in reversed(step.acts)]
    rows += [_act_row(act) for act in reversed(progress.loose)]
    return _joined(rows)


def _newest_first(steps: list[Step]) -> list[tuple[int, Step]]:
    """Those to come, the last on top, then the one that runs, then those done or stopped, the last done first."""
    numbered = list(enumerate(steps))
    to_come = [each for each in numbered if each[1].status == "pending"]
    begun = [each for each in numbered if each[1].status != "pending"]
    return [*reversed(to_come), *sorted(begun, key=lambda each: (each[1].status != "in_progress", -each[0]))]


def _step_row(at: int, step: Step) -> TimelineRow:
    labels = {"in_progress": ("now",), "stopped": ("stopped",)}.get(step.status, ())
    return TimelineRow(
        f"step:{at}", step.text, hollow=step.status == "pending", labels=labels, began=step.began, took=step.took, acts=len(step.acts),
    )


def _act_row(act: Act) -> TimelineRow:
    labels = ("running",) if act.status in RUNNING else ("failed",) if act.status == "failed" else ()
    took = act.ended - act.began if act.began is not None and act.ended is not None else None
    return TimelineRow(f"act:{act.id}", act.title, dot=False, labels=labels, began=act.began, took=took)


def _joined(rows: list[TimelineRow]) -> list[TimelineRow]:
    """The lane's line from the top row's dot to the bottom row's."""
    last = len(rows) - 1
    spans = lambda at: () if last == 0 else ("below",) if at == 0 else ("above",) if at == last else ("through",)  # noqa: E731
    return [TimelineRow(**{**row.__dict__, "spans": spans(at)}) for at, row in enumerate(rows)]
