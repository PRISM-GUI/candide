import concurrent.futures
import contextlib
import functools
import itertools
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from candide.agents import worktree
from candide.agents.events import Notice, Prompted, SessionEnded
from candide.agents.history import History, Past
from candide.agents.preamble import preamble
from candide.agents.preferences import Preferences
from candide.agents.session import AgentSession
from candide.agents.worktree import AgentWorktree
from candide.core.agents import (
    AgentMissing,
    AgentSpec,
    install_agent,
    load_agents,
    resolve_command,
)
from candide.core.core import Core, open_workspace
from candide.core.recent import RecentFolders
from candide.core.trust import Trust, user_settings
from candide.mcp_server import start_mcp, stop_mcp
from candide.plugins.git import inside_repository

_LOGGER = logging.getLogger(__name__)


@dataclass
class Running:
    id: int
    spec: AgentSpec
    place: str
    worktree: AgentWorktree | None
    session: AgentSession | None
    core: Core
    mcp_url: str
    ended: bool = False
    conversation: str = ""  # the agent's id for it, once prompted
    root: Path | None = None  # the project's folder; the window's own, or another for a worker
    task: str = ""  # what a manager agent started it for


class _Stopped(Exception):
    """The session was stopped before its agent started."""


class Sessions:
    def __init__(
        self,
        core: Core,
        on_event: Callable[[int, object], None],
        ask: Callable[[int, str, dict, Callable[[bool], None]], None],
        *,
        agents: list[AgentSpec] | None = None,
        installer: Callable[[AgentSpec], None] = install_agent,
        read_file: Callable[[Path], str | None] | None = None,
        history: History | None = None,
    ):
        """`on_event(session_id, event)` may be called from any thread.
        `ask(session_id, command, arguments, answer)` returns at once; `answer(bool)`
        may be called later from any thread."""
        self._core = core
        self._on_event = on_event
        self._ask = ask
        self._agents = agents if agents is not None else load_agents()
        self._installer = installer
        self._install_lock = threading.Lock()
        self._read_file = read_file
        self._history = history or History(None)
        self._preferences = Preferences(user_settings() / "agent-options.json")
        self._ids = itertools.count(1)
        self._running: dict[int, Running] = {}
        self._tokens: dict[int, str] = {}
        self._approvals: dict[
            int, list[tuple[str, concurrent.futures.Future]]
        ] = {}
        self._cleanup: dict[int, threading.Thread] = {}
        self._observers: list[Callable[[int, object], None]] = []
        self._closed = False
        self._lock = threading.RLock()

    def connect(
        self,
        on_event: Callable[[int, object], None],
        ask: Callable[[int, str, dict, Callable[[bool], None]], None],
        read_file: Callable[[Path], str | None] | None = None,
    ) -> None:
        """`read_file(path)` gives the unsaved text of a file or None; folder sessions use
        it for the agent's file reads, from the agent's thread."""
        with self._lock:
            self._on_event = on_event
            self._ask = ask
            self._read_file = read_file

    def observe(self, callback: Callable[[int, object], None]) -> None:
        """`callback(session_id, event)` too, from any thread, whoever `connect` gave the events to."""
        with self._lock:
            self._observers.append(callback)

    def agents(self) -> list[str]:
        return [spec.name for spec in self._agents]

    def projects(self) -> list[Path]:
        """Where a session can work: this folder, then the ones opened lately that the user trusts and
        git knows."""
        own, trust = Path(self._core.workspace.root).resolve(), Trust()
        others = dict.fromkeys(folder.resolve() for folder in RecentFolders().folders())
        return [own, *(path for path in others if path != own and trust.trusts(path) and inside_repository(path))]

    def prompt(self, id: int, text: str) -> None:
        """A prompt the user did not type: the window learns of it as an event."""
        session = self.get(id).session
        if session is None:
            raise RuntimeError("the agent session is not running")
        session.prompt(text, accepted=lambda: self._emit(id, Prompted(text)))

    def questions(self, id: int) -> list[str]:
        """What the session waits for the user to answer."""
        with self._lock:
            commands = [name for name, _future in self._approvals.get(id, [])]
            running = self._running.get(id)
        asked = running.session.questions if running is not None and running.session is not None else []
        return [*commands, *asked]

    def default_place(self) -> str:
        with self._lock:
            has_folder = any(
                not running.ended and running.place == "folder"
                for running in self._running.values()
            )
        if has_folder and inside_repository(self._core.workspace.root):
            return "worktree"
        return "folder"

    def past(self) -> list[Past]:
        """The conversations that can be continued, newest first."""
        with self._lock:
            open_ones = {running.conversation for running in self._running.values() if running.worktree or not running.ended}
        agents = {spec.name for spec in self._agents}
        worktrees = Path(self._core.workspace.root) / ".candide" / "worktrees"
        return [
            past
            for past in self._history.entries()
            if past.agent in agents
            and past.conversation not in open_ones
            and (not past.worktree or (worktrees / past.worktree).is_dir())
        ]

    def resume(self, past: Past, auto: bool) -> int:
        return self.open(past.agent, past.place, auto, past)

    def _past_worktree(self, past: Past | None) -> AgentWorktree | None:
        """The worktree a past session left; never a folder the history file made up."""
        if past is None:
            return None
        with self._lock:
            if any(running.conversation == past.conversation and not running.ended for running in self._running.values()):
                raise ValueError("this conversation is already open")
        if not past.worktree:
            return None
        found = next((wt for wt in self.leftovers() if wt.name == past.worktree), None)
        if found is None:
            raise ValueError(f"the worktree {past.worktree} is gone, or another session has it")
        return found

    def open(
        self, agent: str, place: str, auto: bool, past: Past | None = None, *, project: Path | None = None, task: str = ""
    ) -> int:
        """`project`: another folder the user trusts, for a worktree there; `task` names the session."""
        with self._lock:
            if self._closed:
                raise RuntimeError("the sessions are closed")
        own = Path(self._core.workspace.root).resolve()
        root = Path(project).expanduser().resolve() if project is not None else own
        if root != own and (place != "worktree" or past is not None):
            raise ValueError("in another project, a session has a worktree of its own")
        self._check_root(root, place)
        kept = self._past_worktree(past)
        if past is not None and (place == "worktree") != (kept is not None):
            raise ValueError("this past session does not say which worktree it had")
        spec = self._spec(agent)
        session_id = next(self._ids)
        command, placeholder = self._command(session_id, spec, place)
        if self._superseded(session_id, placeholder):
            return session_id
        if isinstance(command, AgentMissing):
            self._register_missing(session_id, spec, place, command)
            return session_id
        wt = None
        opened_core = None
        url = token = None
        session = None
        registered = False
        try:
            if place == "worktree":
                wt, opened_core, cwd = self._worktree_core(root, agent, kept)
                session_core = opened_core
            else:
                session_core, cwd = self._core, root
            url, token = self._start_mcp(session_id, session_core)
            session = self._make_session(
                session_id, spec, cwd, auto, url, token, session_core, place, past
            )
            running = Running(
                session_id, spec, place, wt, session, session_core, url,
                conversation=past.conversation if past is not None else "",
                root=root, task=task,
            )
            with self._lock:
                if self._closed:
                    raise RuntimeError("the sessions are closed")
                if self._superseded(session_id, placeholder):
                    raise _Stopped
                self._running[session_id] = running
                self._tokens[session_id] = token
                registered = True
            session.start()
            return session_id
        except _Stopped:
            self._discard_built(root, None if kept else wt, opened_core, url)
            return session_id
        except Exception:
            if registered:
                self.stop(session_id)
            else:
                self._discard_built(root, None if kept else wt, opened_core, url)
            raise

    def _superseded(self, session_id: int, placeholder: Running | None) -> bool:
        """The install placeholder was stopped, closed or forgotten while the adapter installed."""
        if placeholder is None:
            return False
        with self._lock:
            return self._running.get(session_id) is not placeholder or placeholder.ended

    def _check_root(self, root: Path, place: str) -> None:
        if not Trust().trusts(root):
            raise PermissionError(f"{root} is not trusted")
        if place not in ("folder", "worktree"):
            raise ValueError(f"unknown place: {place!r}")
        if place == "worktree" and not inside_repository(root):
            raise ValueError(f"{root} is not a git repository")

    def _spec(self, agent: str) -> AgentSpec:
        spec = next((item for item in self._agents if item.name == agent), None)
        if spec is None:
            raise ValueError(f"unknown agent: {agent!r}")
        return spec

    def _command(self, session_id: int, spec: AgentSpec, place: str):
        """The agent's command and, when it had to be installed first, the placeholder
        session that stood in meanwhile."""
        command = resolve_command(spec)
        if not isinstance(command, AgentMissing) or not spec.npm:
            return command, None
        placeholder = self._register_installing(session_id, spec, place)
        self._emit(session_id, Notice(f"Installing {spec.title}'s adapter…", key="install"))
        try:
            with self._install_lock:
                if isinstance(resolve_command(spec), AgentMissing):
                    self._installer(spec)
        except Exception as error:
            self._emit(session_id, Notice(f"{spec.title}'s adapter did not install", key="install"))
            return AgentMissing(str(error)), placeholder
        self._emit(session_id, Notice(f"{spec.title}'s adapter installed", key="install"))
        return resolve_command(spec), placeholder

    def _register_installing(self, session_id: int, spec: AgentSpec, place: str) -> Running:
        placeholder = Running(session_id, spec, place, None, None, self._core, "")
        with self._lock:
            if self._closed:
                raise RuntimeError("the sessions are closed")
            self._running[session_id] = placeholder
        return placeholder

    def _worktree_core(self, root: Path, agent: str, kept: AgentWorktree | None):
        """A new worktree, or the `kept` one of a past session, which a failure leaves alone."""
        wt = kept or worktree.create(root, agent)
        if kept is None:
            if root == Path(self._core.workspace.root).resolve():
                self._history.forget_worktree(wt.name)  # an old one had this name
        core = None
        try:
            inner = worktree.working_path(root, wt)
            core = open_workspace(inner)
            return wt, core, inner
        except Exception:
            if core is not None:
                core.close()
            if kept is None:
                worktree.discard(root, wt)
            raise

    def _start_mcp(self, session_id: int, session_core: Core):
        return start_mcp(
            session_core,
            approve=lambda info, arguments, sid=session_id: self._approve(
                sid, info, arguments
            ),
        )

    def _make_session(
        self, session_id, spec, cwd, auto, url, token, session_core, place, past
    ) -> AgentSession:
        commands = session_core.commands.list()
        with self._lock:
            reader = self._read_file if place == "folder" else None
        return AgentSession(
            spec,
            cwd,
            lambda event, sid=session_id: self._handle_event(sid, event),
            auto=auto,
            mcp=(url, token),
            preamble=preamble(commands, place),
            bare_preamble=preamble(commands, place, tools=False),
            read_file=reader or (lambda path: None),
            conversation=past.conversation if past is not None else None,
            on_prompt=lambda conversation, text: self._prompted(session_id, conversation, text),
            preferred=self._preferences.of(spec.name),
            on_picked=functools.partial(self._preferences.picked, spec.name),
        )

    def _prompted(self, session_id: int, conversation: str, text: str) -> None:
        with self._lock:
            running = self._running.get(session_id)
            if running is None:
                return
            running.conversation = conversation
        if running.root is not None and running.root != Path(self._core.workspace.root).resolve():
            return  # its project's own window may be writing that history
        name = running.worktree.name if running.worktree is not None else ""
        self._history.prompted(running.spec.name, conversation, running.place, name, text)

    def _discard_built(self, root, wt, opened_core, url) -> None:
        if url is not None:
            with contextlib.suppress(Exception):
                stop_mcp(url)
        if opened_core is not None:
            opened_core.close()
        if wt is not None:
            worktree.discard(root, wt)

    def _register_missing(self, session_id, spec, place, missing) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("the sessions are closed")
            self._running[session_id] = Running(
                session_id, spec, place, None, None, self._core, "", True
            )
        self._emit(session_id, SessionEnded(str(missing)))

    def get(self, id: int) -> Running:
        with self._lock:
            return self._running[id]

    def running(self) -> list[Running]:
        with self._lock:
            return list(self._running.values())

    def set_auto(self, id: int, on: bool) -> None:
        running = self.get(id)
        if running.session is None:
            return
        running.session.auto = on
        if not on:
            return
        notices = []
        with self._lock:
            waiting = self._approvals.pop(id, [])
            for command, future in waiting:
                if not future.done():
                    future.set_result("auto")
                    notices.append(command)
        for command in notices:
            self._emit(id, Notice(f"auto-approved {command}"))

    def stop(self, id: int) -> None:
        with self._lock:
            running = self._running.get(id)
            if running is None:
                return
            if running.ended:
                cleanup = self._cleanup.get(id)
                approvals = []
                already = True
            else:
                running.ended = True
                approvals = self._approvals.pop(id, [])
                cleanup = None
                already = False
        if already:
            if cleanup is not None:
                cleanup.join()
            return
        self._resolve_approvals(approvals, "the session ended")
        if running.session is not None:
            running.session.stop()
        self._cleanup_running(running)

    def forget(self, id: int) -> None:
        """Stops the session and drops it; its worktree stays, listed as a leftover."""
        self.stop(id)
        with self._lock:
            self._running.pop(id, None)
            self._tokens.pop(id, None)
            self._cleanup.pop(id, None)

    def merge(self, id: int) -> tuple[bool, str]:
        running = self.get(id)
        if running.worktree is None:
            return False, "not a worktree session"
        self._wait_cleanup(id)
        return worktree.merge(self._root_of(running), running.worktree, running.worktree.name)

    def discard(self, id: int) -> tuple[bool, str]:
        running = self.get(id)
        if running.worktree is None:
            return False, "not a worktree session"
        self.stop(id)
        return worktree.discard(self._root_of(running), running.worktree)

    def _root_of(self, running: Running) -> Path:
        return running.root or self._core.workspace.root

    def merge_leftover(self, wt: AgentWorktree) -> tuple[bool, str]:
        self._refuse_owned(wt)
        return worktree.merge(self._core.workspace.root, wt, wt.name)

    def discard_leftover(self, wt: AgentWorktree) -> tuple[bool, str]:
        self._refuse_owned(wt)
        return worktree.discard(self._core.workspace.root, wt)

    def leftovers(self) -> list[AgentWorktree]:
        with self._lock:
            owned = {
                running.worktree.path.resolve()
                for running in self._running.values()
                if running.worktree is not None
            }
        return [
            wt
            for wt in worktree.leftovers(self._core.workspace.root)
            if wt.path.resolve() not in owned
        ]

    def _refuse_owned(self, wt: AgentWorktree) -> None:
        with self._lock:
            owned = any(
                running.worktree is not None
                and running.worktree.path.resolve() == wt.path.resolve()
                for running in self._running.values()
            )
        if owned:
            raise ValueError("this worktree belongs to a session")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            ids = list(self._running)
            pending = [
                entry for group in self._approvals.values() for entry in group
            ]
            self._approvals.clear()
        self._resolve_approvals(pending, "the session ended")
        stoppers = [threading.Thread(target=self.stop, args=(id,)) for id in ids]
        for stopper in stoppers:
            stopper.start()
        for stopper in stoppers:
            stopper.join()
        with self._lock:
            self._running.clear()

    def _wait_cleanup(self, id: int) -> None:
        with self._lock:
            cleanup = self._cleanup.get(id)
        if cleanup is not None:
            cleanup.join()

    def _handle_event(self, session_id: int, event: object) -> None:
        if isinstance(event, SessionEnded):
            self._ended_by_agent(session_id)
        self._emit(session_id, event)

    def _ended_by_agent(self, session_id: int) -> None:
        with self._lock:
            running = self._running.get(session_id)
            if running is None or running.ended:
                return
            running.ended = True
            approvals = self._approvals.pop(session_id, [])
            thread = threading.Thread(
                target=self._cleanup_running,
                args=(running,),
                name="candide-agent-cleanup",
                daemon=True,
            )
            self._cleanup[session_id] = thread
        self._resolve_approvals(approvals, "the session ended")
        thread.start()

    def _cleanup_running(self, running: Running) -> None:
        if running.session is not None:
            with contextlib.suppress(Exception):
                running.session.stop()
        with contextlib.suppress(Exception):
            stop_mcp(running.mcp_url)
        if running.worktree is not None:
            running.core.close()

    def _emit(self, session_id: int, event: object) -> None:
        # Read under the lock: connect() may replace the listener from another thread.
        with self._lock:
            callbacks = [self._on_event, *self._observers]
        for callback in callbacks:
            try:
                callback(session_id, event)
            except Exception:
                _LOGGER.exception("agent session event listener failed")

    def _approve(self, session_id: int, info, arguments: dict) -> bool | str:
        notice_auto = False
        refusal = None
        future = None
        with self._lock:
            running = self._running.get(session_id)
            if running is None or running.ended or running.session is None:
                refusal = "the session ended"
            elif running.session.auto:
                notice_auto = True
            else:
                future = concurrent.futures.Future()
                self._approvals.setdefault(session_id, []).append((info.name, future))
        if future is None:
            if notice_auto:
                self._emit(session_id, Notice(f"auto-approved {info.name}"))
                return True
            return refusal

        def answer(allowed: bool) -> None:
            with self._lock:
                if not future.done():
                    future.set_result(bool(allowed))

        try:
            with self._lock:
                ask = self._ask
            ask(session_id, info.name, arguments, answer)
        except Exception:
            answer(False)
        result = future.result()
        self._forget_approval(session_id, future)
        if result is True:
            self._emit(session_id, Notice(f"allowed {info.name}"))
            return True
        if result is False:
            self._emit(session_id, Notice(f"denied {info.name}"))
            return False
        if result == "auto":
            return True
        return str(result)

    def _forget_approval(
        self, session_id: int, future: concurrent.futures.Future
    ) -> None:
        with self._lock:
            group = self._approvals.get(session_id)
            if group:
                self._approvals[session_id] = [
                    entry for entry in group if entry[1] is not future
                ]
                if not self._approvals[session_id]:
                    self._approvals.pop(session_id, None)

    def _resolve_approvals(self, approvals, value: str) -> None:
        with self._lock:
            for _, future in approvals:
                if not future.done():
                    future.set_result(value)
