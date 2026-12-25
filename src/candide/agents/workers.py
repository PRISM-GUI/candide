"""What a manager agent does with other agents: the agents.* commands
(docs/superpowers/specs/2026-12-23-manager-agent-design.md)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from candide.agents import remote, worktree
from candide.agents.conversation import Waiting
from candide.agents.events import MessageChunk, Prompted, SessionEnded, ToolCall
from candide.agents.history import title_of
from candide.agents.sessions import Sessions
from candide.core.core import Core
from candide.core import ssh
from candide.core.ssh import SshError
from candide.plugins.git import Git

MAX_WORKERS = 4
_LONGEST_WAIT = 50.0  # seconds: an MCP client gives up on a tool after about a minute
_LOOK_SECONDS = 0.5
_MOST_SAID = 20_000  # characters
_MOST_DIFF = 60_000
_MOST_NEW_FILES = 50


@dataclass
class _Worker:
    task: str
    said: list[str] = field(default_factory=list)  # since it last used a tool: at the end, its answer
    said_before: bool = False  # what follows starts anew


class Workers:
    """The sessions these commands started; no other session can be reached through them."""

    def __init__(self, core: Core, sessions: Sessions):
        self._core = core
        self._sessions = sessions
        self._workers: dict[int, _Worker] = {}
        self._ends: dict[int, str] = {}  # why a session ended; also one that ended before it was a worker
        self._changed = threading.Condition()
        self._starting = 0
        sessions.observe(self._event)
        core.commands.command("agents.start", mutating=True, always_asks=_is_elsewhere)(self.start)
        for name, function, mutating in (
            ("agents.choices", self.choices, False),
            ("agents.send", self.send, True),
            ("agents.wait", self.wait, False),
            ("agents.read", self.read, False),
            ("agents.changes", self.changes, False),
            ("agents.stop", self.stop, False),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def choices(self) -> dict[str, list[str]]:
        """The agents agents.start can take."""
        return {"agents": self._sessions.agents()}

    def start(self, task: str, agent: str = "", machine: str = "", folder: str = "") -> str:
        """Start a worker: another agent that does `task` in a git worktree of its own. It knows nothing
        of this conversation, so the task says all it needs. The user answers its questions, reviews and
        merges its work. It can work on another computer: `machine` is a host of the user's ssh configuration
        and `folder` a clone of this project there, both as the user named them."""
        if not task.strip():
            raise ValueError("say what the worker has to do")
        if bool(machine) != bool(folder):
            raise ValueError("give both the machine and the folder there")
        elsewhere = f"{ssh.checked_host(machine)}:{ssh.checked_folder(folder)}" if machine else ""
        known = self._sessions.agents()
        if agent and agent not in known:
            raise ValueError(f"unknown agent {agent!r}: one of {', '.join(known)}")
        with self._changed:
            if self._alive() + self._starting >= MAX_WORKERS:
                raise RuntimeError(f"{MAX_WORKERS} workers are running already: stop one that is done")
            self._starting += 1
        try:
            id = self._sessions.open(agent or self._default_agent(), "worktree", False, task=title_of(task), elsewhere=elsewhere)
            with self._changed:
                self._workers[id] = _Worker(title_of(task))
        finally:
            with self._changed:
                self._starting -= 1
        if self._sessions.get(id).session is None:
            return f"{id}: did not start: {self._ends.get(id, 'the user stopped it')}"
        self._sessions.prompt(id, task)
        return self._line(id)

    def send(self, id: int, text: str) -> str:
        """Give a worker more to do, or answer what it asked in its text. One that still works gets it
        when its turn ends."""
        self._worker(id)
        if not self._sessions.submit(id, Waiting(text)):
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
            worker = self._workers.get(id)
            if worker is not None and isinstance(event, (Prompted, ToolCall)):
                worker.said_before = True
            elif worker is not None and isinstance(event, MessageChunk):
                if worker.said_before:
                    worker.said, worker.said_before = [], False
                worker.said.append(event.text)
            self._changed.notify_all()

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

    def _default_agent(self) -> str:
        """The one the user has open, most likely the manager's own kind."""
        open_ones = [running.spec.name for running in self._sessions.running() if not running.ended]
        return (open_ones or self._sessions.agents())[0]


def _is_elsewhere(arguments: dict) -> bool:
    return bool(arguments.get("machine") or arguments.get("folder"))


def _diff(root: Path, wt: worktree.AgentWorktree) -> str:
    """Committed or not, against where its branch started."""
    code, base, _ = Git(root)._run(["git", "merge-base", "HEAD", wt.branch])
    if code != 0:
        return ""
    git, diff = Git(wt.path), ["git", "diff", "--no-ext-diff", "--no-textconv"]
    _code, tracked, _err = git._run([*diff, base.strip()])
    _code, names, _err = git._run(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    new = [name for name in names.split("\0") if name][:_MOST_NEW_FILES]
    return tracked + "".join(git._run([*diff, "--no-index", "--", "/dev/null", name])[1] for name in new)
