import itertools
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from candide.agents import worktree
from candide.agents.events import Notice, SessionEnded
from candide.agents.preamble import preamble
from candide.agents.session import AgentSession
from candide.agents.worktree import AgentWorktree
from candide.core.agents import AgentMissing, AgentSpec, load_agents, resolve_command
from candide.core.core import Core, open_workspace
from candide.core.trust import Trust
from candide.mcp_server import start_mcp, stop_mcp
from candide.plugins.git import inside_repository


@dataclass
class Running:
    id: int
    spec: AgentSpec
    place: str
    worktree: AgentWorktree | None
    session: AgentSession
    core: Core
    mcp_url: str


class _Approval:
    def __init__(self):
        self.event = threading.Event()
        self.result = False
        self.released = False

    def answer(self, allowed: bool) -> None:
        if self.released or self.event.is_set():
            return
        self.result = bool(allowed)
        self.event.set()

    def release(self) -> None:
        self.released = True
        if not self.event.is_set():
            self.result = False
            self.event.set()


class Sessions:
    def __init__(
        self,
        core: Core,
        on_event: Callable[[int, object], None],
        ask: Callable[[int, str, dict, Callable[[bool], None]], None],
        *,
        agents: list[AgentSpec] | None = None,
    ):
        """`on_event(session_id, event)` may be called from any thread.
        `ask(session_id, command, arguments, answer)` returns at once; `answer(bool)`
        may be called later from any thread."""
        self._core = core
        self._on_event = on_event
        self._ask = ask
        self._agents = agents if agents is not None else load_agents()
        self._ids = itertools.count(1)
        self._running: dict[int, Running] = {}
        self._tokens: dict[int, str] = {}
        self._approvals: dict[int, list[_Approval]] = {}
        self._lock = threading.RLock()

    def default_place(self) -> str:
        with self._lock:
            has_folder = any(running.place == "folder" for running in self._running.values())
        if has_folder and inside_repository(self._core.workspace.root):
            return "worktree"
        return "folder"

    def open(self, agent: str, place: str, auto: bool) -> int:
        root = Path(self._core.workspace.root).resolve()
        if not Trust().trusts(root):
            raise PermissionError(f"{root} is not trusted")
        if place not in ("folder", "worktree"):
            raise ValueError(f"unknown place: {place!r}")
        if place == "worktree" and not inside_repository(root):
            raise ValueError(f"{root} is not a git repository")
        spec = next((item for item in self._agents if item.name == agent), None)
        if spec is None:
            raise ValueError(f"unknown agent: {agent!r}")
        session_id = next(self._ids)
        command = resolve_command(spec)
        if isinstance(command, AgentMissing):
            self._emit(session_id, SessionEnded(str(command)))
            return session_id
        wt = None
        session_core = self._core
        cwd = root
        url = token = None
        try:
            if place == "worktree":
                wt = worktree.create(root, agent)
                Trust().trust(wt.path)
                session_core = open_workspace(wt.path)
                cwd = wt.path
            text = preamble(session_core.commands.list(), place)
            url, token = start_mcp(
                session_core,
                approve=lambda info, arguments, sid=session_id: self._approve(
                    sid, info, arguments
                ),
            )
            session = AgentSession(
                spec,
                cwd,
                lambda event, sid=session_id: self._emit(sid, event),
                auto=auto,
                mcp=(url, token),
                preamble=text,
            )
            running = Running(
                session_id, spec, place, wt, session, session_core, url
            )
            with self._lock:
                self._running[session_id] = running
                self._tokens[session_id] = token
            session.start()
            return session_id
        except Exception:
            if url is not None:
                stop_mcp(url)
            if wt is not None:
                session_core.close()
                worktree.discard(root, wt)
            raise

    def get(self, id: int) -> Running:
        with self._lock:
            return self._running[id]

    def running(self) -> list[Running]:
        with self._lock:
            return list(self._running.values())

    def set_auto(self, id: int, on: bool) -> None:
        self.get(id).session.auto = on

    def stop(self, id: int) -> None:
        self._release_approvals(id)
        with self._lock:
            running = self._running.pop(id, None)
            self._tokens.pop(id, None)
        if running is None:
            return
        running.session.stop()
        stop_mcp(running.mcp_url)
        if running.worktree is not None:
            running.core.close()

    def merge(self, id: int) -> tuple[bool, str]:
        running = self.get(id)
        if running.worktree is None:
            return False, "not a worktree session"
        return worktree.merge(
            self._core.workspace.root, running.worktree, running.worktree.name
        )

    def discard(self, id: int) -> tuple[bool, str]:
        running = self.get(id)
        if running.worktree is None:
            return False, "not a worktree session"
        self._release_approvals(id)
        running.session.stop()
        stop_mcp(running.mcp_url)
        with self._lock:
            self._running.pop(id, None)
            self._tokens.pop(id, None)
        result = worktree.discard(self._core.workspace.root, running.worktree)
        running.core.close()
        return result

    def leftovers(self) -> list[AgentWorktree]:
        return worktree.leftovers(self._core.workspace.root)

    def close(self) -> None:
        self._release_approvals()
        with self._lock:
            ids = list(self._running)
        for id in ids:
            self.stop(id)

    def _emit(self, session_id: int, event: object) -> None:
        self._on_event(session_id, event)

    def _approve(self, session_id: int, info, arguments: dict) -> bool:
        running = self.get_optional(session_id)
        if running is None:
            return False
        if running.session.auto:
            self._emit(session_id, Notice(f"auto-approved {info.name}"))
            return True
        approval = _Approval()
        with self._lock:
            self._approvals.setdefault(session_id, []).append(approval)
        try:
            self._ask(session_id, info.name, arguments, approval.answer)
        except Exception:
            approval.answer(False)
        approval.event.wait()
        self._forget_approval(session_id, approval)
        return approval.result

    def get_optional(self, session_id: int) -> Running | None:
        with self._lock:
            return self._running.get(session_id)

    def _forget_approval(self, session_id: int, approval: _Approval) -> None:
        with self._lock:
            group = self._approvals.get(session_id)
            if group and approval in group:
                group.remove(approval)
            if group == []:
                self._approvals.pop(session_id, None)

    def _release_approvals(self, session_id: int | None = None) -> None:
        with self._lock:
            if session_id is None:
                groups = list(self._approvals.values())
                self._approvals.clear()
            else:
                groups = [self._approvals.pop(session_id, [])]
        for group in groups:
            for approval in group:
                approval.release()
