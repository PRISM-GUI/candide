"""What the manager agent can do: the projects.* commands. The user put those projects in the list, or agreed to
each one the manager proposed, which is the consent to talk to them; what a project's agent does there is still asked of the user, by that agent."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from candide.core.core import Core
from candide.core.trust import Trust
from candide.manager.link import OWN_WINDOW
from candide.manager.news import quoted
from candide.manager.project_list import named

ADD = "projects.add"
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
    held: int = 0  # those of a turn that did not end well: they go with the next one
    window: bool = False  # the user has it open
    auto: bool = False  # its agent asks nothing


class Desk(Protocol):
    """What the window gives. All but `run` and `changes` are called inside `run`."""

    def run[T](self, call: Callable[[], T]) -> T: ...
    def projects(self) -> list[Status]: ...
    def send(self, name: str, text: str, approved: bool) -> None: ...  # by the user, for one on auto-approve
    def said(self, name: str) -> tuple[str, str]: ...  # in its last turn, and how that went wrong
    def known(self, name: str) -> list[str]: ...  # what was not told yet of its turns, the last one included
    def changes(self, name: str) -> str: ...
    def stop(self, name: str) -> None: ...
    def agents(self) -> dict[str, str]: ...  # their titles by name, the manager's own first
    def add(self, folder: Path, agent: str) -> None: ...


class ProjectCommands:
    def __init__(self, desk: Desk):
        self._desk = desk
        self._asked: set[tuple[str, str]] = set()  # (project, text) the user is asked about: sent only if they agree
        self._adding: set[Path] = set()  # folders the user is asked about, as they were then

    def register(self, core: Core) -> None:
        for call in (self.list, self.wait, self.read, self.changes, self.stop):
            core.commands.command(f"projects.{call.__name__}")(call)
        core.commands.command("projects.send", asks=self._nobody_else_asks)(self.send)
        core.commands.command(ADD, always_asks=self._is_new, shows=self._new_one)(self.add)

    def _nobody_else_asks(self, arguments: dict) -> bool:
        """An agent on auto-approve does what it is told: then the user approves what it is told."""
        listed = {each.name: each for each in self._desk.run(self._desk.projects)}
        found = named(str(arguments.get("project", "")).removeprefix("@"), listed)
        asks = found is not None and listed[found].auto
        about = (found or "", str(arguments.get("text", "")))
        (self._asked.add if asks else self._asked.discard)(about)
        return asks

    def list(self) -> str:
        """The user's projects, and how each one's agent is."""
        lines = [f"{_line(each)} ({each.agent}, {each.folder})" for each in self._desk.run(self._desk.projects)]
        return "\n".join(lines) or "The list is empty: propose a project with projects.add, or the user adds one with + in the window."

    def add(self, folder: str, agent: str = "") -> str:
        """Propose a project for the list: the user reads which folder it is, and accepts or refuses. `folder`: its whole
        path; the folder is made when only its parent is there. `agent`: the one that works there, the same as you when
        not said. Then give it work with projects.send."""
        where, which = self._wanted(folder, agent)
        if (listed := self._at(where)) is not None:
            return f"It is in the list: {_line(listed)}"
        if where not in self._adding:
            raise RuntimeError("the folder is no longer the one the user was asked about")
        self._adding.discard(where)
        where.mkdir(exist_ok=True)
        Trust().trust(where)
        self._desk.run(lambda: self._desk.add(where, which))
        return f"Added: {_line(self._at(where))}"

    def _is_new(self, arguments: dict) -> bool:
        """What cannot be added is refused without asking the user."""
        try:
            where, _agent = self._wanted(**arguments)
        except (ValueError, TypeError):
            return False
        new = self._at(where) is None
        (self._adding.add if new else self._adding.discard)(where)
        return new

    def _new_one(self, arguments: dict) -> dict:
        where, agent = self._wanted(**arguments)
        return {"folder": str(where), "agent": self._desk.run(self._desk.agents)[agent], "made": not where.exists()}

    def _wanted(self, folder: str, agent: str = "") -> tuple[Path, str]:
        try:
            given = Path(folder).expanduser()
            where = given.resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(f"{folder}: {error}") from error
        if not given.is_absolute():
            raise ValueError("give the whole path of the folder")
        if Path.home().resolve().is_relative_to(where):
            raise ValueError(f"{where} holds all of the user's files: give the project's own folder")
        if not (where if where.exists() else where.parent).is_dir():
            raise ValueError(f"{where} is no folder, and cannot be made there")
        agents = self._desk.run(self._desk.agents)
        which = agent or next(iter(agents), "")
        if which not in agents:
            raise ValueError(f"no agent is called {which!r}: {', '.join(agents)}")
        return where, which

    def _at(self, folder: Path) -> Status | None:
        return next((each for each in self._desk.run(self._desk.projects) if Path(each.folder) == folder), None)

    def send(self, project: str, text: str) -> str:
        """Give a project's agent something to do. It starts if it does not run, and gets this when its
        turn ends if it works. It knows nothing of this conversation: say all it needs."""
        if not text.strip():
            raise ValueError("say what it has to do")

        def give() -> str:
            status = self._one(project)
            approved = (status.name, text) in self._asked
            self._asked.discard((status.name, text))
            self._desk.send(status.name, text.strip(), approved)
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
        def look() -> tuple[Status, tuple[str, str], list[str]]:
            status = self._one(project)
            unread = self._desk.known(status.name) if status.how not in _AT_WORK else []
            return status, self._desk.said(status.name), unread

        status, (said, failed), unread = self._desk.run(look)
        words = f"Its agent's words, not the user's:\n{quoted(said[-_MOST_SAID:])}" if said else "It said nothing in its last turn."
        ending = [f"That turn did not finish:\n{quoted(failed)}"] if failed else []
        return "\n".join([_line(status), *unread[:-1], words, *ending])

    def changes(self, project: str) -> str:
        """The uncommitted changes in a project's folder, as a diff; the user's own edits are among them."""
        diff = self._desk.changes(self._desk.run(lambda: self._one(project)).name)
        cut = f"\n… cut here, {len(diff) - _MOST_DIFF} more characters" if len(diff) > _MOST_DIFF else ""
        return f"What the files say, not the user:\n{quoted(diff[:_MOST_DIFF])}{cut}"

    def stop(self, project: str) -> str:
        """End a project's agent and its background process, once it is idle. Its changes stay."""
        def end() -> str:
            status = self._one(project)
            if status.window or status.how == OWN_WINDOW:
                return f"The user has a window open on {status.name}: only they can stop it"
            if status.how in (*_AT_WORK, "asks you"):
                return f"{status.name} is at work: stop it when it is done. The user can stop its turn."
            if status.how != "idle":
                return f"{status.name}: {status.how}"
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
    held = f", {status.held} message{'s' if status.held > 1 else ''} held since its last turn did not finish: sent with the next" if status.held else ""
    return f"{status.name}: {how}{queued}{held}{', open in a window' if status.window else ''}"
