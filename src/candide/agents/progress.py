"""Where an agent is in its work, for its progress line and its timeline: the steps of its plan (ACP's plan updates),
the tool calls under each, and when each began and ended. Pure: told the session's events, with the time of those that
happen now (None for a conversation read again)."""

from __future__ import annotations

from dataclasses import dataclass, field

from candide.agents.events import Led, Milestone, Plan, Prompted, Reported, SessionEnded, ToolCall, TurnEnded

RUNNING = ("pending", "in_progress")  # a tool call's status before it ends


@dataclass
class Act:
    """A tool call."""

    id: str
    title: str
    status: str
    began: float | None = None
    ended: float | None = None


@dataclass(frozen=True)
class Done:
    """A milestone, and when."""

    what: Milestone
    time: float


@dataclass
class Step:
    """One entry of the plan: "pending", "in_progress", "completed", or "stopped" when its turn ended badly as it ran."""

    text: str
    status: str = "pending"
    began: float | None = None
    ended: float | None = None
    acts: list[Act] = field(default_factory=list)
    doing: str = ""  # what it does, as an agent without a plan says
    state: str = ""  # "waiting_user", "waiting_agent" or "blocked", as it says; "" or "working" else

    @property
    def took(self) -> float | None:
        return self.ended - self.began if self.began is not None and self.ended is not None else None


_MOST_MILESTONES = 100


class Progress:
    def __init__(self) -> None:
        self.steps: list[Step] = []
        self.loose: list[Act] = []  # tool calls while no step runs
        self.milestones: list[Done] = []
        self.began: float | None = None  # the first prompt that happened now
        self.led: float | None = None  # when another agent started it
        self.rested: float | None = None  # when its last turn ended; None while it works
        self._acts: dict[str, Act] = {}
        self._planned = False  # it keeps a plan: what it reports is not needed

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
            self._planned = True
            self._plan(event, now)
        elif isinstance(event, Reported) and not self._planned:
            self._reported(event, now)
        elif isinstance(event, Milestone) and now is not None:
            self.milestones = [*self.milestones, Done(event, now)][-_MOST_MILESTONES:]
        elif isinstance(event, ToolCall):
            self._act(event, now)
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self._turn_ended(event, now)

    def _plan(self, plan: Plan, now: float | None) -> None:
        # simplify: a step is known again by its words; one the agent rewords starts again, its times lost.
        before = {step.text: step for step in self.steps}
        self.steps = [self._step(before.pop(text, None) or Step(text), status, now) for text, status in plan.entries]

    def _reported(self, said: Reported, now: float | None) -> None:
        status = lambda at: "completed" if at < said.step else "in_progress" if at == said.step else "pending"  # noqa: E731
        self._plan(Plan(tuple((f"Step {at}", status(at)) for at in range(1, said.total + 1))), now)
        if (step := self.current) is not None:
            step.doing, step.state = said.activity, said.state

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
    """"3/6 · Run the tests · 4 min": the steps done, the one that runs and its minutes, what it did last, then the steps of the sub-agents
    it leads, all together; "" without a plan. `now`: None leaves the minutes out."""
    said = [f"{progress.done}/{progress.total}"] if progress.total else []
    if (step := progress.current) is not None:
        said.append(_short(step.doing or step.text))
        if now is not None and step.began is not None:
            said.append(minutes(now - step.began))
    if progress.milestones and progress.rested is None:
        said.append(_short(progress.milestones[-1].what.text))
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


_FEWEST_DONE = 2  # timed steps done, for an estimate
_KNOWN_WORDS = {"test": ("test",), "build": ("build", "compil")}  # in a step's words: it runs what Candide timed


def estimate(progress: Progress, now: float, known: dict[str, float]) -> tuple[float, float] | None:
    """Seconds left, (low, high), from how long the steps done took, the middle half of them; a step that runs the tests
    or the build takes at least as long as they last did (`known`, by "test" and "build"). None when too few steps
    were timed to tell."""
    took = sorted(step.took for step in progress.steps if step.status == "completed" and step.took is not None)
    if len(took) < _FEWEST_DONE:
        return None
    usual = (_quartile(took, 0.25), _quartile(took, 0.75))
    left = [(step, 0.0) for step in progress.steps if step.status == "pending"]
    if (step := progress.current) is not None:
        left.append((step, now - step.began if step.began is not None else 0.0))
    low = sum(max(0.0, max(usual[0], _at_least(step, known)) - spent) for step, spent in left)
    high = sum(max(0.0, max(usual[1], _at_least(step, known)) - spent) for step, spent in left)
    return low, high


def _at_least(step: Step, known: dict[str, float]) -> float:
    """What Candide timed of what the step's words say it runs."""
    words = step.text.lower()
    return max((known.get(kind, 0.0) for kind, stems in _KNOWN_WORDS.items() if any(stem in words for stem in stems)), default=0.0)


def _quartile(values: list[float], share: float) -> float:
    at = share * (len(values) - 1)
    below = int(at)
    above = min(below + 1, len(values) - 1)
    return values[below] + (values[above] - values[below]) * (at - below)


def said_estimate(seconds: tuple[float, float]) -> str:
    low, high = (round(each / 60) for each in seconds)
    if high <= 1:
        return "about a minute left (an estimate)"
    if low == high:
        return f"about {high} min left (an estimate)"
    return f"about {max(low, 1)}–{high} min left (an estimate)"
