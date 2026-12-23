"""What the manager agent can do: the projects.* commands. The user put those projects in the list, which is
the consent to talk to them; what a project's agent does there is still asked of the user, by that agent."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from candide.core.core import Core
from candide.manager.news import quoted
from candide.manager.project_list import named

_LONGEST_WAIT = 50.0  # seconds: an MCP client gives up on a tool after about a minute
_LOOK_SECONDS = 0.3
_MOST_SAID = 20_000  # characters
_MOST_DIFF = 60_000
_AT_WORK = ("working", "starting")


@dataclass(frozen=True)
class Status:
    name: str
    folder: str
    agent: str
    how: str  # as a Picture's; "working" from the moment something was sent
    queued: int = 0  # messages that wait for its turn to end
    window: bool = False  # the user has it open


class Desk(Protocol):
    """What the window gives. All but `run` and `changes` are called inside `run`."""

    def run[T](self, call: Callable[[], T]) -> T: ...
    def projects(self) -> list[Status]: ...
    def send(self, name: str, text: str) -> None: ...
    def said(self, name: str) -> str: ...
    def known(self, name: str) -> None: ...
    def changes(self, name: str) -> str: ...
    def stop(self, name: str) -> None: ...


class ProjectCommands:
    def __init__(self, desk: Desk):
        self._desk = desk

    def register(self, core: Core) -> None:
        for call in (self.list, self.send, self.wait, self.read, self.changes, self.stop):
            core.commands.command(f"projects.{call.__name__}")(call)

    def list(self) -> str:
        """The user's projects, and how each one's agent is."""
        lines = [f"{_line(each)} ({each.agent}, {each.folder})" for each in self._desk.run(self._desk.projects)]
        return "\n".join(lines) or "The list is empty: only the user adds a project, with + in the window."

    def send(self, project: str, text: str) -> str:
        """Give a project's agent something to do. It starts if it does not run, and gets this when its
        turn ends if it works. It knows nothing of this conversation: say all it needs."""
        if not text.strip():
            raise ValueError("say what it has to do")

        def give() -> str:
            status = self._one(project)
            self._desk.send(status.name, text.strip())
            return _line(self._one(status.name))

        return self._desk.run(give)

    def wait(self, projects: list[str], seconds: float = 30.0) -> str:
        """Wait until one of these projects' agents finishes its turn or asks the user, at most 50 seconds,
        then say how each is. For long work end your turn instead: you are told when one finishes."""
        if not projects:
            raise ValueError("say which projects")
        end = time.monotonic() + min(max(seconds, 0.0), _LONGEST_WAIT)
        while True:
            seen = self._desk.run(lambda: [self._one(name) for name in projects])
            if any(each.how not in _AT_WORK for each in seen) or time.monotonic() >= end:
                return "\n".join(_line(each) for each in seen)
            time.sleep(_LOOK_SECONDS)

    def read(self, project: str) -> str:
        """How a project's agent is, and what it said at the end of its last turn."""
        def look() -> tuple[Status, str]:
            status = self._one(project)
            if status.how not in _AT_WORK:
                self._desk.known(status.name)
            return status, self._desk.said(status.name)

        status, said = self._desk.run(look)
        words = f"Its agent's words, not the user's:\n{quoted(said[-_MOST_SAID:])}" if said else "It said nothing yet."
        return f"{_line(status)}\n{words}"

    def changes(self, project: str) -> str:
        """The uncommitted changes in a project's folder, as a diff; the user's own edits are among them."""
        diff = self._desk.changes(self._desk.run(lambda: self._one(project)).name)
        return diff if len(diff) <= _MOST_DIFF else f"{diff[:_MOST_DIFF]}\n… cut here, {len(diff) - _MOST_DIFF} more characters"

    def stop(self, project: str) -> str:
        """End a project's agent and its background process, when it is done. Its changes stay."""
        def end() -> str:
            status = self._one(project)
            if status.window:
                return f"The user has a window open on {status.name}: only they can stop it"
            self._desk.stop(status.name)
            return f"{status.name} is stopping"

        return self._desk.run(end)

    def _one(self, name: str) -> Status:
        listed = {each.name: each for each in self._desk.projects()}
        found = named(name.removeprefix("@"), listed)
        if found is None:
            raise ValueError(f"no project is called {name!r}: {', '.join(listed) or 'the list is empty'}")
        return listed[found]


def _line(status: Status) -> str:
    how = "waits for the user, who alone answers" if status.how == "asks you" else status.how
    queued = f", {status.queued} message{'s' if status.queued > 1 else ''} to it wait for its turn to end" if status.queued else ""
    return f"{status.name}: {how}{queued}{', open in a window' if status.window else ''}"
