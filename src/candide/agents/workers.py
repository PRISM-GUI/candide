"""What a manager agent does with other agents: the agents.* commands
(docs/superpowers/specs/2026-12-23-manager-agent-design.md)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import pydantic

from candide.agents import remote, worktree
from candide.agents.conversation import Waiting
from candide.agents.events import MessageChunk, Prompted, Reported, SessionEnded, ToolCall
from candide.agents.history import title_of
from candide.agents.sessions import Sessions
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core import ssh
from candide.core.ssh import SshError
from candide.plugins.git import Git

_LONGEST_WAIT = 50.0  # seconds: an MCP client gives up on a tool after about a minute
_LOOK_SECONDS = 0.5
_MOST_SAID = 20_000  # characters
_MOST_DIFF = 60_000
_MOST_NEW_FILES = 50
_STATES = ("working", "waiting_user", "waiting_agent", "blocked")
_STATE = "working; waiting_user: you wait for the user's answer; waiting_agent: for another agent; blocked: you cannot go on."
_MOST_STEPS, _MOST_ACTIVITY = 100, 200
_BASE = (
    'Where the worktree begins. "project": the project\'s branch, for a task of its own (the default). "leader": your own '
    "work as it is now, commits and uncommitted changes, to go on with it or split it. Else a branch, tag or commit of the "
    "project. Its changes are reviewed against where it began."
)


@dataclass
class _Worker:
    task: str
    said: list[str] = field(default_factory=list)  # since it last used a tool: at the end, its answer
    said_before: bool = False  # what follows starts anew
    parent: int | None = None  # the session of the agent that started it; None: the user's command


class Workers:
    """The sessions these commands started; no other session can be reached through them. An agent they started
    starts its own, sub-agents, as deep as the user allows: each ends with the one that started it."""

    def __init__(self, core: Core, sessions: Sessions):
        self._core = core
        self._sessions = sessions
        self._workers: dict[int, _Worker] = {}
        self._ends: dict[int, str] = {}  # why a session ended; also one that ended before it was a worker
        self._changed = threading.Condition()
        self._starting = 0
        self._allowed: set[tuple[int, str]] = set()  # (session, agent): it started one of that kind, the user allowing
        sessions.observe(self._event)
        core.workers = self
        self.serve(core)

    def serve(self, core: Core) -> None:
        """Its commands, in `core`: this project's, or the worktree of one of its agents, for that agent's sub-agents."""
        core.commands.command("agents.start", mutating=True, always_asks=self._always_asks)(self.start)
        for name, function, mutating in (
            ("agents.choices", self.choices, False),
            ("agents.send", self.send, True),
            ("agents.wait", self.wait, False),
            ("agents.read", self.read, False),
            ("agents.changes", self.changes, False),
            ("agents.stop", self.stop, False),
            ("agents.report_progress", self.report_progress, False),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def report_progress(
        self, step: int, total: int, activity: str = "", state: Annotated[str, pydantic.Field(description=_STATE)] = "working",
    ) -> str:
        """Where you are in your work, when you keep no to-do list: step `step` of `total`, what you do now. The user
        sees it in your tab and your timeline."""
        caller = self._caller()
        if caller is None:
            raise ValueError("only an agent reports its progress, from its session")
        if not 1 <= step <= total <= _MOST_STEPS:
            raise ValueError(f"step is from 1 to the total, and the total at most {_MOST_STEPS}")
        if state not in _STATES:
            raise ValueError(f"state is one of {', '.join(_STATES)}")
        self._sessions.tell(caller, Reported(step, total, " ".join(activity.split())[:_MOST_ACTIVITY], state))
        return f"Told: step {step} of {total}."

    def choices(self) -> dict[str, list[str]]:
        """The agents agents.start can take."""
        return {"agents": self._sessions.agents()}

    def start(
        self, task: str, agent: str = "", machine: str = "", folder: str = "",
        base: Annotated[str, pydantic.Field(description=_BASE)] = "project",
    ) -> str:
        """Start a worker: another agent that does `task` in a git worktree of its own. It knows nothing
        of this conversation, so the task says all it needs. The user answers its questions, reviews and
        merges its work. It can work on another computer: `machine` is a host of the user's ssh configuration
        and `folder` a clone of this project there, both as the user named them. A worker starts its own the same way,
        sub-agents: of its own kind unless `agent` names another (agents.choices), which the user is asked for once.
        `base` is where its worktree begins: "project", the project's branch, for a task of its own (the default);
        "leader", your own work as it is now, your commits and what you have not committed yet, to go on with it or
        to split it; or a branch, tag or commit of the project. Its changes are then reviewed against that."""
        if not task.strip():
            raise ValueError("say what the worker has to do")
        if bool(machine) != bool(folder):
            raise ValueError("give both the machine and the folder there")
        elsewhere = f"{ssh.checked_host(machine)}:{ssh.checked_folder(folder)}" if machine else ""
        known = self._sessions.agents()
        if agent and agent not in known:
            raise ValueError(f"unknown agent {agent!r}: one of {', '.join(known)}")
        parent = self._caller()
        levels = self._core.settings.current.agent_levels
        if parent is not None and self._level(parent) >= levels:
            raise RuntimeError(f"agents start agents {levels} level{'s' if levels > 1 else ''} deep at most: do it yourself")
        at_once = self._core.settings.current.agents_at_once
        with self._changed:
            if self._alive() + self._starting >= at_once:
                raise RuntimeError(f"{at_once} workers are running already: stop one that is done")
            self._starting += 1
        kind = agent or self._default_agent(parent)
        try:
            start = self._start_of(base, parent, elsewhere)
            id = self._sessions.open(kind, "worktree", False, task=title_of(task), elsewhere=elsewhere, start=start)
            with self._changed:
                self._workers[id] = _Worker(title_of(task), parent=parent)
                if parent is not None:
                    self._allowed.add((parent, kind))
        finally:
            with self._changed:
                self._starting -= 1
        if parent is not None:
            try:
                self._sessions.lead(id, parent, start.said)
                with self._changed:
                    orphan = parent in self._ends
            except KeyError:  # the user closed it
                orphan = True
            if orphan:  # it ended while this one started, too early for `_event` to stop it
                self._sessions.stop(id)
                return f"{id}: did not start: the agent that asked for it ended"
        if self._sessions.get(id).session is None:
            return f"{id}: did not start: {self._ends.get(id, 'the user stopped it')}"
        self._sessions.prompt(id, task)
        given = f": {', '.join(start.files)}" if start.files else ""
        return f"{self._line(id)}\nIt starts {start.said}{given}."

    def _start_of(self, base: str, parent: int | None, elsewhere: str) -> worktree.Start:
        """Where the worktree begins: the project's HEAD, the leader's work, or a ref of the project."""
        root = Path(self._core.workspace.root).resolve()
        if base == "project":
            code, branch, _ = Git(root)._run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
            named = branch.strip() if code == 0 and branch.strip() not in ("", "HEAD") else "the project's branch"
            return worktree.Start(said=f"from {named}")
        if elsewhere:
            raise ValueError("on another machine, a worker starts from the project's branch: base \"project\"")
        if base == "leader":
            if parent is None:
                raise ValueError('base "leader" is for an agent that starts a sub-agent from its own work')
            leader = self._sessions.get(parent)
            if leader.worktree is not None and remote.of(leader.root, leader.worktree) is not None:
                raise ValueError("the leader works on another machine: its work is not here to start from")
            return worktree.start_at_work(leader.worktree.path if leader.worktree is not None else root)
        return worktree.start_at_ref(root, base)

    def send(self, id: int, text: str, urgent: bool = False) -> str:
        """Give a worker more to do, or answer what it asked in its text. One that still works gets it
        when its turn ends; `urgent`, for a correction: between two of its tool calls."""
        self._worker(id)
        if not self._sessions.submit(id, Waiting(text), urgent):
            raise RuntimeError("the agent session is not running")
        return self._line(id)

    def wait(self, ids: list[int], seconds: float = 30.0) -> str:
        """Wait until one of these workers finishes its turn, at most 50 seconds, then say how each is.
        Call it again while they work. One that waits for the user is theirs to answer, not yours."""
        for id in ids:
            self._worker(id)
        deadline = time.monotonic() + min(max(seconds, 0.0), _LONGEST_WAIT)
        with self._changed:
            while all(self._busy(id) for id in ids) and (left := deadline - time.monotonic()) > 0:
                self._changed.wait(min(left, _LOOK_SECONDS))
        return "\n".join(self._line(id) for id in ids)

    def read(self, id: int) -> str:
        """How a worker is, and the last thing it said."""
        worker = self._worker(id)
        with self._changed:
            said = "".join(worker.said)[-_MOST_SAID:].strip()
        return f"{self._line(id)}\n\n{said or '(it said nothing yet)'}"

    def changes(self, id: int) -> str:
        """The files a worker changed, and their diff."""
        self._worker(id)
        running = self._sessions.get(id)
        wt, root = running.worktree, running.root
        if wt is None or root is None or not wt.path.is_dir():
            return "it has no worktree any more"
        stale = ""
        try:
            remote.bring(root, wt)
        except SshError as error:
            stale = f"{error}. As it was when last read:\n"
        files = worktree.changed_files(root, wt)
        if not files:
            return f"{stale}it changed nothing"
        diff = _diff(root, wt)
        cut = f"\n… {len(diff) - _MOST_DIFF} more characters: read the files in {wt.path}" if len(diff) > _MOST_DIFF else ""
        return stale + "\n".join(files) + "\n\n" + diff[:_MOST_DIFF] + cut

    def stop(self, id: int) -> str:
        """End a worker that is done. Its changes stay for the user to review and merge."""
        self._worker(id)
        self._sessions.stop(id)
        return self._line(id)

    def _worker(self, id: int) -> _Worker:
        with self._changed:
            worker = self._workers.get(id)
        if worker is None:
            raise ValueError(f"{id} is no worker started with agents.start")
        try:
            self._sessions.get(id)
        except KeyError:
            raise ValueError(f"the user closed worker {id}") from None
        return worker

    def _event(self, id: int, event: object) -> None:
        with self._changed:
            if isinstance(event, SessionEnded):
                self._ends[id] = event.message
                if led := [each for each, worker in self._workers.items() if worker.parent == id]:
                    # Not on this thread: a session that stops waits for its own, and this one may be told so.
                    threading.Thread(target=self._stop_all, args=(led,), name="candide-sub-agents-stop", daemon=True).start()
            worker = self._workers.get(id)
            if worker is not None and isinstance(event, (Prompted, ToolCall)):
                worker.said_before = True
            elif worker is not None and isinstance(event, MessageChunk):
                if worker.said_before:
                    worker.said, worker.said_before = [], False
                worker.said.append(event.text)
            self._changed.notify_all()

    def _stop_all(self, ids: list[int]) -> None:
        for id in ids:
            self._sessions.stop(id)

    def _caller(self) -> int | None:
        """The session of the agent that asks: one of the user's, or a worker; None for the user."""
        id = CALLER.get()
        try:
            return self._sessions.get(id).id if id is not None else None
        except KeyError:
            return None

    def _level(self, id: int | None) -> int:
        """0 for a session the user started, 1 for a worker it started, and so on."""
        worker = self._workers.get(id) if id is not None else None
        return 0 if worker is None else 1 + self._level(worker.parent)

    def _always_asks(self, arguments: dict) -> bool:
        """Beyond this computer, or an agent of another kind the first time: it may use another account of the user."""
        if _is_elsewhere(arguments):
            return True
        parent = self._caller()
        if parent is None:
            return False
        kind = arguments.get("agent") or self._default_agent(parent)
        return kind != self._sessions.get(parent).spec.name and (parent, kind) not in self._allowed

    def _state(self, id: int) -> str:
        try:
            running = self._sessions.get(id)
        except KeyError:
            return "closed by the user"
        if running.ended or running.session is None:
            return f"ended: {self._ends[id]}" if id in self._ends else "ended"
        if questions := self._sessions.questions(id):
            return "waits for the user: " + "; ".join(questions)
        return "working" if running.busy else "finished its turn"

    def _busy(self, id: int) -> bool:
        return self._state(id).startswith(("working", "waits"))

    def _alive(self) -> int:
        return sum(not self._state(id).startswith(("ended", "closed")) for id in self._workers)

    def _line(self, id: int) -> str:
        running = self._sessions.get(id)
        where = f" in {running.root}" if running.root != Path(self._core.workspace.root).resolve() else ""
        where += f" on {running.machine.host}" if running.machine is not None else ""
        branch = f" [{running.worktree.branch}]" if running.worktree is not None else ""
        waiting = len(self._sessions.waiting(id))
        queued = f" ({waiting} message{'s' if waiting > 1 else ''} to it wait)" if waiting else ""
        return f"{id}: {running.spec.title}{branch}{where}, {self._workers[id].task}: {self._state(id)}{queued}"

    def _default_agent(self, parent: int | None = None) -> str:
        """The kind of the agent that asks; else the one the user has open, most likely the manager's own kind."""
        if parent is not None:
            return self._sessions.get(parent).spec.name
        open_ones = [running.spec.name for running in self._sessions.running() if not running.ended]
        return (open_ones or self._sessions.agents())[0]


def _is_elsewhere(arguments: dict) -> bool:
    return bool(arguments.get("machine") or arguments.get("folder"))


def _diff(root: Path, wt: worktree.AgentWorktree) -> str:
    """Committed or not, against where its work began."""
    base = worktree.base_of(root, wt)
    if not base:
        return ""
    git, diff = Git(wt.path), ["git", "diff", "--no-ext-diff", "--no-textconv"]
    _code, tracked, _err = git._run([*diff, base])
    _code, names, _err = git._run(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    new = [name for name in names.split("\0") if name][:_MOST_NEW_FILES]
    return tracked + "".join(git._run([*diff, "--no-index", "--", "/dev/null", name])[1] for name in new)
