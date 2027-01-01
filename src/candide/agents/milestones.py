"""What moves an agent's timeline by itself, and the reminder to one that says nothing of where it is."""

from __future__ import annotations

import time
from collections.abc import Callable

from candide.agents.events import Milestone, Plan, Prompted, Reported
from candide.core.commands import CALLER
from candide.core.output import Output, OutputEvent

_QUIET_SECONDS = 300.0
_MOST_TITLE = 60


def follow_runs(output: Output, tell: Callable[[int, Milestone], None]) -> Callable[[], None]:
    """`tell(session, milestone)` at the end of each run that an agent started. Returns what ends it."""
    begun: dict[int, tuple[int, str]] = {}  # run -> (session, title)

    def happened(event: OutputEvent) -> None:
        if event.kind == "start" and (session := CALLER.get()) is not None:  # told on the thread that starts it
            begun[event.run] = session, event.title
        elif event.kind == "finish" and event.run in begun:
            session, title = begun.pop(event.run)
            tell(session, Milestone(f"{_short(title)}: {event.summary}", event.tone == "error"))

    return output.observe(happened)


def commit_of(name: str, arguments: dict, answer: object) -> Milestone | None:
    """What a tool's call committed, None for another or one that failed."""
    if name != "git.commit" or not isinstance(answer, tuple) or not answer[0]:
        return None
    return Milestone(f"Commit: {_short(arguments['message'].strip().splitlines()[0])}", is_commit=True)


class Quiet:
    """How long an agent said nothing of its progress, for a reminder once in a while."""

    def __init__(self, now: Callable[[], float] = time.monotonic):
        self._now = now
        self._said = self._reminded = now()

    def heard(self, event: object) -> None:
        if isinstance(event, (Plan, Reported, Prompted)):
            self._said = self._reminded = self._now()

    def reminder(self) -> str:
        """For the answer of a tool, "" when none is due."""
        now = self._now()
        if now - self._reminded < _QUIET_SECONDS:
            return ""
        self._reminded = now
        return (
            f"(From Candide: you said nothing of your progress for {int((now - self._said) // 60)} min, and the user follows it. Update your "
            "to-do list, or call agents.report_progress.)"
        )


def _short(title: str) -> str:
    line = " ".join(title.split())
    return line if len(line) <= _MOST_TITLE else line[: _MOST_TITLE - 1] + "…"
