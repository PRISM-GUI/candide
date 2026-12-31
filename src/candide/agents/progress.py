"""Where an agent is in its work, for its progress line and its timeline: the steps of its plan (ACP's plan updates),
the tool calls under each, and when each began and ended. Pure: told the session's events, with the time of those that
happen now (None for a conversation read again)."""

from __future__ import annotations

from dataclasses import dataclass, field

from candide.agents.events import Led, Plan, Prompted, SessionEnded, ToolCall, TurnEnded

RUNNING = ("pending", "in_progress")  # a tool call's status before it ends


@dataclass
class Act:
    """A tool call."""

    id: str
    title: str
    status: str
    began: float | None = None
    ended: float | None = None


@dataclass
class Step:
    """One entry of the plan: "pending", "in_progress", "completed", or "stopped" when its turn ended badly as it ran."""

    text: str
    status: str = "pending"
    began: float | None = None
    ended: float | None = None
    acts: list[Act] = field(default_factory=list)

    @property
    def took(self) -> float | None:
        return self.ended - self.began if self.began is not None and self.ended is not None else None


class Progress:
    def __init__(self) -> None:
        self.steps: list[Step] = []
        self.loose: list[Act] = []  # tool calls while no step runs
        self.began: float | None = None  # the first prompt that happened now
        self.led: float | None = None  # when another agent started it
        self.rested: float | None = None  # when its last turn ended; None while it works
        self._acts: dict[str, Act] = {}

    @property
    def done(self) -> int:
        return sum(step.status == "completed" for step in self.steps)

    @property
    def total(self) -> int:
        return len(self.steps)

    @property
    def current(self) -> Step | None:
        return next((step for step in self.steps if step.status == "in_progress"), None)

    def apply(self, event: object, now: float | None = None) -> None:
        if isinstance(event, Prompted):
            self.began = self.began if self.began is not None else now
            self.rested = None
        elif isinstance(event, Led):
            self.led = now
        elif isinstance(event, Plan):
            self._plan(event, now)
        elif isinstance(event, ToolCall):
            self._act(event, now)
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self._turn_ended(event, now)

    def _plan(self, plan: Plan, now: float | None) -> None:
        # simplify: a step is known again by its words; one the agent rewords starts again, its times lost.
        before = {step.text: step for step in self.steps}
        self.steps = [self._step(before.pop(text, None) or Step(text), status, now) for text, status in plan.entries]

    @staticmethod
    def _step(step: Step, status: str, now: float | None) -> Step:
        if status in ("in_progress", "completed") and step.began is None:
            step.began = now
        if status == "completed" and step.ended is None:
            step.ended = now
        step.status = status
        return step

    def _act(self, call: ToolCall, now: float | None) -> None:
        act = self._acts.get(call.id)
        if act is None:
            act = self._acts[call.id] = Act(call.id, call.title, call.status, began=now)
            (self.current.acts if self.current is not None else self.loose).append(act)
        act.title, act.status = call.title or act.title, call.status
        if call.status not in RUNNING and act.ended is None:
            act.ended = now

    def _turn_ended(self, event: TurnEnded | SessionEnded, now: float | None) -> None:
        self.rested = now
        if isinstance(event, TurnEnded) and event.went_well:
            return  # the agent goes on with its plan at the next prompt
        for step in self.steps:
            if step.status == "in_progress":
                step.status, step.ended = "stopped", now


_MOST_SAID = 40


def progress_line(progress: Progress, subs: list[Progress], now: float | None) -> str:
    """"3/6 · Run the tests · 4 min": the steps done, the one that runs and its minutes, then the steps of the sub-agents
    it leads, all together; "" without a plan. `now`: None leaves the minutes out."""
    said = [f"{progress.done}/{progress.total}"] if progress.total else []
    if (step := progress.current) is not None:
        said.append(_short(step.text))
        if now is not None and step.began is not None:
            said.append(minutes(now - step.began))
    planned = [each for each in subs if each.total]
    if planned:
        said.append(f"sub-agents {sum(each.done for each in planned)}/{sum(each.total for each in planned)}")
    return " · ".join(said)


def minutes(seconds: float) -> str:
    whole = int(seconds // 60)
    if whole < 1:
        return "<1 min"
    return f"{whole} min" if whole < 60 else f"{whole // 60} h {whole % 60:02d}"


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _MOST_SAID else line[: _MOST_SAID - 1] + "…"
