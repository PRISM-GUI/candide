import concurrent.futures
import contextlib
import functools
import itertools
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from candide.agents import remote, worktree
from candide.agents.conversation import Conversation, Waiting
from candide.agents.events import (
    INTERRUPTED,
    OptionsChanged,
    Answered,
    ApprovalAsk,
    Led,
    Notice,
    PermissionAsk,
    PromptImage,
    Prompted,
    SessionEnded,
    ToolCall,
    TurnEnded,
    WaitingChanged,
    approval_key,
    permission_key,
)
from candide.agents.history import History, Past
from candide.agents.known_options import offered_anywhere
from candide.agents.preamble import Gained, preamble
from candide.agents.preferences import Preferences
from candide.agents.milestones import Quiet, commit_of, follow_runs
from candide.agents.progress import RUNNING
from candide.agents.remote import Machine
from candide.agents.worktree import AgentWorktree
from candide.core.agents import (
    AgentMissing,
    AgentSpec,
    install_agent,
    load_agents,
    resolve_command,
)
from candide.core import npm
from candide.core.core import Core, open_workspace
from candide.core.recent import RecentFolders
from candide.core.ssh import SshError
from candide.core.trust import Trust, user_settings
from candide.plugins.git import inside_repository

if TYPE_CHECKING:  # it and the tool server take two seconds to import: the first session does it, not every window
    from candide.agents.session import AgentSession

_LOGGER = logging.getLogger(__name__)
_LONG_TOOL_SECONDS = 30.0  # that an urgent message waits for the end of a tool call


@dataclass
class Running:
    id: int
    spec: AgentSpec
    place: str
    worktree: AgentWorktree | None
    session: "AgentSession | None"
    core: Core
    mcp_url: str
    ended: bool = False
    conversation: str = ""  # the agent's id for it, once prompted
    root: Path | None = None  # the project's folder; the window's own, or another for a worker
    machine: Machine | None = None  # the other computer its agent works on; `worktree` is then the mirror
    task: str = ""  # what a manager agent started it for
    parent: int | None = None  # the session of the agent that started it, which it ends with
    purpose: object = None  # what the window started it for: an issue, a failed run
    busy: bool = False  # from a prompt until its turn's end is told
    stopping: bool = False  # by the user, in this turn: some agents end it as if they were done
    waiting: list[Waiting] = field(default_factory=list)
    turn: int = 0  # how many it was given
    tools: set[str] = field(default_factory=set)  # its tool calls going on
    hurried: bool = False  # what waits goes as soon as no tool call is going on
    interrupted: bool = False  # the turn was stopped for it
    quiet: Quiet = field(default_factory=Quiet)
    talk: Conversation = field(default_factory=Conversation)


WriteFile = Callable[[Path, str, str | None], bool | None]


@dataclass
class _Approval:
    id: int
    command: str
    always: bool = False  # only the user answers, whatever the session approves by itself
    decided: bool = False  # the first answer counts
    future: concurrent.futures.Future = field(default_factory=concurrent.futures.Future)


def general_preferences() -> Preferences:
    return Preferences(user_settings() / "agent-options.json")


class _Stopped(Exception):
    """The session was stopped before its agent started."""


class Sessions:
    def __init__(
        self,
        core: Core,
        on_event: Callable[[int, object], None] | None = None,
        *,
        agents: list[AgentSpec] | None = None,
        installer: Callable[[AgentSpec], None] = install_agent,
        read_file: Callable[[Path], str | None] | None = None,
        history: History | None = None,
        preferences: Preferences | None = None,
        chosen: Mapping[str, str | bool] | None = None,
        own_folder: bool = False,
    ):
        """`on_event(session_id, event)` may be called from any thread, and must not wait. `own_folder`: the
        workspace is a folder Candide made, which nobody has to trust. `chosen`, by category of option, is what
        the next session begins with, a past one too; it may change."""
        self._core = core
        self._on_event = on_event
        self._telling = threading.RLock()  # an event is kept and told as one step; taken before _lock
        self._agents = agents if agents is not None else load_agents()
        self._installer = installer
        self._install_lock = threading.Lock()
        self._not_updated: set[str] = set()  # adapters whose update failed: tried again by the next Candide, not each session
        self._read_file = read_file
        self._write_file: WriteFile | None = None
        self._history = history or History(None)
        self._preferences = preferences or general_preferences()
        self._chosen = chosen if chosen is not None else {}
        self._offers = offered_anywhere()
        self._own_folder = own_folder
        self._ids = itertools.count(1)
        self._running: dict[int, Running] = {}
        self._tokens: dict[int, str] = {}
        self._approvals: dict[int, list[_Approval]] = {}
        self._approval_ids = itertools.count(1)
        self._cleanup: dict[int, threading.Thread] = {}
        self._observers: list[Callable[[int, object], None]] = []
        self._followers: list[Callable[[int, object], None]] = []
        self._closed = False
        self._lock = threading.RLock()
        self._unfollow = follow_runs(core.output, self._emit)

    def connect(
        self,
        on_event: Callable[[int, object], None],
        read_file: Callable[[Path], str | None] | None = None,
        past: Callable[[int, object], None] | None = None,
        write_file: WriteFile | None = None,
    ) -> None:
        """A window listens. `past` is first told all that each session said before, then `on_event`
        what comes: nothing is lost or told twice. `read_file(path)` gives the unsaved text of a file
        or None; folder sessions use it for the agent's file reads, from the agent's thread, and `write_file`
        (see AgentSession) for its writes."""
        with self._telling:
            if past is not None:
                self._tell_past(past)
            self._on_event = on_event
            self._read_file = read_file
            self._write_file = write_file

    def follow(
        self, on_event: Callable[[int, object], None], past: Callable[[int, object], None]
    ) -> Callable[[], None]:
        """As `connect`, for any number of listeners beside the window; the answer ends it."""
        with self._telling:
            self._tell_past(past)
            self._followers.append(on_event)

        def unfollow() -> None:
            with self._telling:
                if on_event in self._followers:
                    self._followers.remove(on_event)

        return unfollow

    def _tell_past(self, past: Callable[[int, object], None]) -> None:
        for running in self.running():
            for event in running.talk.events():
                past(running.id, event)

    def disconnect(self) -> None:
        """The window goes; the agents go on, and what they ask waits for the next one."""
        with self._telling:
            self._on_event = None
            self._read_file = None
            self._write_file = None

    def observe(self, callback: Callable[[int, object], None]) -> Callable[[], None]:
        """`callback(session_id, event)` too, from any thread, whoever `connect` gave the events to.
        The answer ends it."""
        with self._lock:
            self._observers.append(callback)

        def unsubscribe() -> None:
            with self._lock:
                if callback in self._observers:
                    self._observers.remove(callback)

        return unsubscribe

    def agents(self) -> list[str]:
        return [spec.name for spec in self._agents]

    def projects(self) -> list[Path]:
        """Where a session can work: this folder, then the ones opened lately that the user trusts and
        git knows."""
        own, trust = Path(self._core.workspace.root).resolve(), Trust()
        others = dict.fromkeys(folder.resolve() for folder in RecentFolders().folders())
        return [own, *(path for path in others if path != own and trust.trusts(path) and inside_repository(path))]

    def prompt(
        self, id: int, text: str, files: list[tuple[Path, str]] = [], images: list[PromptImage] = []
    ) -> None:
        """Gives the agent something to do now; RuntimeError when it works or has ended."""
        running = self.get(id)
        with self._lock:
            if running.busy:
                raise RuntimeError("a turn is already running")
            running.busy = True
        self._give(running, Waiting(text, files, images))

    def _give(self, running: Running, message: Waiting) -> None:
        """Whoever calls it made the session busy: nothing slips in before the message."""
        goes_on = running.interrupted
        with self._lock:
            running.stopping = running.hurried = running.interrupted = False
            running.turn += 1
            running.tools.clear()
        try:
            if running.session is None:
                raise RuntimeError("the agent session is not running")
            running.session.prompt(
                message.text, message.files, message.images,
                accepted=lambda: self._emit(running.id, Prompted(
                    message.text, time.strftime("%H:%M"), tuple(each.told for each in message.attached),
                )),
                goes_on=goes_on,
            )
        except RuntimeError:
            running.busy = False
            raise

    def submit(self, id: int, message: Waiting, urgent: bool = False) -> bool:
        """The message goes now, or after the turn when the agent works, and after those that wait
        already. False, with a notice in the chat, when the agent has ended. `urgent`: before those, and between two tool
        calls of the turn, but not over a question the user has to answer."""
        with self._lock:
            running = self._running[id]
            running.waiting.insert(0 if urgent else len(running.waiting), message)
            first = None if running.busy else running.waiting.pop(0)
            running.busy = True
        sent = first is None or self._send(running, first)
        if not sent:
            with self._lock:
                running.waiting = [each for each in running.waiting if each is not message]
        if first is not message:
            self._emit(id, WaitingChanged())
        if urgent and first is None:
            self._hurry(running)
        return sent

    def deliver_now(self, id: int) -> None:
        """The user wants the first message that waits to go now. An agent that asks them something has its answer with it."""
        with self._lock:
            running = self._running[id]
            first = running.waiting.pop(0) if running.waiting and not running.busy else None
            running.busy = running.busy or first is not None
        if first is not None:
            self._send(running, first)
            self._emit(id, WaitingChanged())
        elif running.waiting:
            self._hurry(running, over_questions=True)

    def _hurry(self, running: Running, over_questions: bool = False) -> None:
        """ACP has no way to say something within a turn: it is stopped, and the message begins the next one, in the same
        conversation. Between two tool calls, so that none is cut, unless one lasts."""
        asks = bool(self.questions(running.id))
        with self._lock:
            running.hurried = True
            now = asks and over_questions or not running.tools and not asks
        if now:
            self._interrupt(running, running.turn)
        else:
            self._hurry_later(running)

    def _hurry_later(self, running: Running) -> None:
        later = threading.Timer(_LONG_TOOL_SECONDS, self._hurry_over, (running, running.turn))
        later.daemon = True
        later.start()

    def _hurry_over(self, running: Running, turn: int) -> None:
        """A tool call lasts. One that waits for the user does nothing meanwhile: what waits goes once they answered."""
        if running.turn != turn or not running.hurried or running.ended:
            return
        if self.questions(running.id):
            self._hurry_later(running)
        else:
            self._interrupt(running, turn)

    def _interrupt(self, running: Running, turn: int) -> None:
        with self._lock:
            if running.turn != turn or running.interrupted or not running.hurried or not running.busy or running.session is None:
                return
            running.interrupted = True
            turn_of_it = running.session.turns
            unanswered = self._approvals.pop(running.id, [])
        for asked in unanswered:  # else the user could still allow what nobody waits for any more
            self._emit(running.id, Answered(approval_key(asked.id), "not needed any more"))
        self._resolve_approvals(unanswered, "the turn was stopped for a message")
        running.session.interrupt(turn_of_it)

    def _tool_told(self, running: Running, call: ToolCall) -> None:
        with self._lock:
            (running.tools.add if call.status in RUNNING else running.tools.discard)(call.id)
            due = running.hurried and not running.tools
        if due:
            self._interrupt(running, running.turn)

    def _send(self, running: Running, message: Waiting) -> bool:
        """What does not go waits again, the first."""
        try:
            self._give(running, message)
        except RuntimeError as error:
            with self._lock:
                running.waiting.insert(0, message)
            self.note(running.id, str(error))
            return False
        return True

    def waiting(self, id: int) -> tuple[Waiting, ...]:
        with self._lock:
            running = self._running.get(id)
            return tuple(running.waiting) if running is not None else ()

    def take_back(self, id: int) -> Waiting | None:
        """The last message that waits, which then does not go."""
        with self._lock:
            running = self._running[id]
            message = running.waiting.pop() if running.waiting else None
            running.hurried = running.hurried and bool(running.waiting)
        if message is not None:
            self._emit(id, WaitingChanged())
        return message

    def cancel(self, id: int) -> None:
        """Ends the agent's turn; what waits is not sent."""
        running = self.get(id)
        if running.session is not None:
            running.stopping = True
            running.session.cancel()

    def is_busy(self, id: int) -> bool:
        return self.get(id).busy

    def note(self, id: int, text: str) -> None:
        """A line of Candide's own in the chat."""
        self._emit(id, Notice(text))

    def choose(self, id: int, ask_id: int, option_id: str) -> bool:
        """The user's answer to a PermissionAsk. The first one counts: False for a later one."""
        with self._telling:
            running = self.get(id)
            open_ones = [each for each in running.talk.open_questions() if isinstance(each, PermissionAsk)]
            asked = next((each for each in open_ones if each.id == ask_id), None)
            if asked is None or running.session is None:
                return False
            name = next((name for option, name, _kind in asked.options if option == option_id), None)
            if name is None:
                raise ValueError(f"no such answer: {option_id!r}")
            running.session.answer(ask_id, option_id)
            answered = Answered(permission_key(ask_id), f"chose {name}")
            self._tell(id, answered)
        self._notify(id, answered)
        return True

    def decide(self, id: int, ask_id: int, allowed: bool) -> bool:
        """The user's answer to an ApprovalAsk; the first one counts, False for a later one."""
        with self._lock:
            waiting = next((each for each in self._approvals.get(id, []) if each.id == ask_id), None)
            if waiting is None or waiting.decided or waiting.future.done():
                return False
            waiting.decided = True
            # Told first: the command starts as soon as the future holds the answer.
        self._emit(id, Answered(approval_key(ask_id), "allowed" if allowed else "denied"))
        with self._lock:
            if not waiting.future.done():
                waiting.future.set_result(bool(allowed))
        return True

    def questions(self, id: int) -> list[str]:
        """What the session waits for the user to answer."""
        with self._lock:
            commands = [waiting.command for waiting in self._approvals.get(id, [])]
            running = self._running.get(id)
        asked = running.session.questions if running is not None and running.session is not None else []
        return [*commands, *asked]

    def open_questions(self) -> list[tuple[int, PermissionAsk | ApprovalAsk]]:
        """What each session waits for the user to answer, with the session's id."""
        with self._telling:
            return [(running.id, each) for running in self.running() for each in running.talk.open_questions()]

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

    def again(self, id: int) -> int:
        """Another session in the place of one that ended, with its conversation when it had one. The old one stays
        until it is forgotten."""
        before = self.get(id)
        if not before.ended:
            raise ValueError("this session has not ended")
        if before.root not in (None, Path(self._core.workspace.root).resolve()):
            raise ValueError(f"open {before.root} to continue this session there")
        self._wait_cleanup(id)
        name = before.worktree.name if before.worktree is not None else ""
        past = Past(before.spec.name, before.conversation, before.place, name, before.task, time.time())
        auto = before.session is not None and before.session.auto
        continued = self.open(
            before.spec.name, before.place, auto, past if before.conversation else None, task=before.task, before=before
        )
        self.get(continued).purpose = before.purpose
        return continued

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
        self, agent: str, place: str, auto: bool, past: Past | None = None, *, project: Path | None = None, task: str = "",
        elsewhere: str = "", before: Running | None = None, start: worktree.Start = worktree.Start(),
    ) -> int:
        """`project`: another folder the user trusts, for a worktree there; `task` names the session.
        `elsewhere`: a clone of this project on another machine, as `box:~/prog/project`, for a worktree there. `before`: the
        ended session whose place it takes. `start`: where a new worktree begins, the project's HEAD unless told."""
        with self._lock:
            if self._closed:
                raise RuntimeError("the sessions are closed")
        own = Path(self._core.workspace.root).resolve()
        root = Path(project).expanduser().resolve() if project is not None else own
        if root != own and (place != "worktree" or past is not None):
            raise ValueError("in another project, a session has a worktree of its own")
        if elsewhere and (place != "worktree" or root != own):
            raise ValueError("on another machine, a session has a worktree of this project")
        self._check_root(root, place)
        kept = before.worktree if before is not None else self._past_worktree(past)
        if past is not None and (place == "worktree") != (kept is not None):
            raise ValueError("this past session does not say which worktree it had")
        spec = self._spec(agent)
        if elsewhere or (kept is not None and remote.of(root, kept) is not None):
            return self._open_elsewhere(spec, auto, past, kept, elsewhere, task)
        session_id = next(self._ids)
        command, placeholder = self._command(session_id, spec, place, (root, own))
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
                wt, opened_core, cwd = self._worktree_core(root, agent, kept, start)
                session_core = opened_core
            else:
                session_core, cwd = self._core, root
            if opened_core is not None:
                follow_runs(opened_core.output, self._emit)  # it goes with the session
            url, token = self._start_mcp(session_id, session_core)
            session = self._make_session(
                session_id, spec, cwd, auto, url, token, session_core, place, past, (root, own)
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

    def _open_elsewhere(
        self, spec: AgentSpec, auto: bool, past: Past | None, kept: AgentWorktree | None, elsewhere: str, task: str
    ) -> int:
        """Without Candide's tools: they answer for this machine."""
        from candide.agents.session import AgentSession

        root = Path(self._core.workspace.root).resolve()
        wt = kept or remote.create(root, spec.name, *remote.parse(elsewhere))
        try:
            if kept is None:
                self._history.forget_worktree(wt.name)
            machine = Machine(root, wt, remote.of(root, wt))
            session_id = next(self._ids)
            session = AgentSession(
                spec, worktree.working_path(root, wt), lambda event: self._handle_event(session_id, event),
                machine=machine, auto=auto, preamble=preamble([], "worktree", tools=False, machine=machine.host),
                **self._kept_choices(session_id, spec, past),
            )
            running = Running(
                session_id, spec, "worktree", wt, session, self._core, "",
                conversation=past.conversation if past is not None else "", root=root, machine=machine, task=task,
            )
            with self._lock:
                if self._closed:
                    raise RuntimeError("the sessions are closed")
                self._running[session_id] = running
        except Exception:
            if kept is None:
                remote.discard(root, wt)
            raise
        session.start()
        if kept is None and (note := remote.note(wt)):
            self._emit(session_id, Notice(note))
        return session_id

    def _superseded(self, session_id: int, placeholder: Running | None) -> bool:
        """The install placeholder was stopped, closed or forgotten while the adapter installed."""
        if placeholder is None:
            return False
        with self._lock:
            return self._running.get(session_id) is not placeholder or placeholder.ended

    def _check_root(self, root: Path, place: str) -> None:
        own = self._own_folder and root == Path(self._core.workspace.root).resolve()
        if not own and not Trust().trusts(root):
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

    def _command(self, session_id: int, spec: AgentSpec, place: str, projects: tuple[Path, ...]):
        """The agent's command and, when it had to be installed first, the placeholder
        session that stood in meanwhile. It is never a program of `projects`."""
        command = resolve_command(spec, outside=projects)
        if not spec.npm or not _to_install(spec, command) or (spec.npm in self._not_updated and not isinstance(command, AgentMissing)):
            return command, None
        placeholder = self._register_installing(session_id, spec, place)
        self._emit(session_id, Notice(f"Installing {spec.title}'s adapter…", key="install"))
        try:
            with self._install_lock:
                if _to_install(spec, resolve_command(spec, outside=projects)):
                    self._installer(spec)
        except Exception as error:
            if not isinstance(command, AgentMissing):  # the one there runs: a computer offline keeps its agent
                self._not_updated.add(spec.npm)
                self._emit(session_id, Notice(f"{spec.title}'s adapter did not update: the one installed runs", key="install"))
                return command, placeholder
            self._emit(session_id, Notice(f"{spec.title}'s adapter did not install", key="install"))
            return AgentMissing(str(error)), placeholder
        self._emit(session_id, Notice(f"{spec.title}'s adapter installed", key="install"))
        return resolve_command(spec, outside=projects), placeholder

    def _register_installing(self, session_id: int, spec: AgentSpec, place: str) -> Running:
        placeholder = Running(session_id, spec, place, None, None, self._core, "")
        with self._lock:
            if self._closed:
                raise RuntimeError("the sessions are closed")
            self._running[session_id] = placeholder
        return placeholder

    def _worktree_core(self, root: Path, agent: str, kept: AgentWorktree | None, start: worktree.Start = worktree.Start()):
        """A new worktree, or the `kept` one of a past session, which a failure leaves alone."""
        wt = kept or worktree.create(root, agent, start=start)
        if kept is None:
            if root == Path(self._core.workspace.root).resolve():
                self._history.forget_worktree(wt.name)  # an old one had this name
        core = None
        try:
            inner = worktree.working_path(root, wt)
            core = open_workspace(inner, host=self._core)
            return wt, core, inner
        except Exception:
            if core is not None:
                core.close()
            if kept is None:
                worktree.discard(root, wt)
            raise

    def _start_mcp(self, session_id: int, session_core: Core):
        from candide.mcp_server import start_mcp

        return start_mcp(
            session_core,
            approve=lambda info, arguments, sid=session_id: self._approve(
                sid, info, arguments
            ),
            caller=session_id,
            told=lambda name, arguments, answer: self._answered(session_id, session_core, name, arguments, answer),
        )

    def _answered(self, session_id: int, core: Core, name: str, arguments: dict, answer: object) -> str:
        """What to add to a tool's answer."""
        if (commit := commit_of(name, arguments, answer)) is not None:
            self._emit(session_id, commit)
        with self._lock:
            running = self._running.get(session_id)
        reports = any(info.name == "agents.report_progress" for info in core.commands.list())
        return running.quiet.reminder() if running is not None and reports else ""

    def _make_session(
        self, session_id, spec, cwd, auto, url, token, session_core, place, past, projects
    ) -> "AgentSession":
        from candide.agents.session import AgentSession

        commands = session_core.commands.list()
        return AgentSession(
            spec,
            cwd,
            lambda event, sid=session_id: self._handle_event(sid, event),
            projects=projects,
            auto=auto,
            mcp=(url, token),
            preamble=preamble(commands, place, finds_tools=spec.finds_tools, empty=place == "folder" and not session_core.workspace.files()),
            bare_preamble=preamble(commands, place, tools=False),
            news=Gained(session_core.commands, place),
            read_file=self._read_unsaved if place == "folder" else (lambda path: None),
            write_file=self._write_unsaved if place == "folder" else (lambda path, text, seen: None),
            **self._kept_choices(session_id, spec, past),
        )

    def _kept_choices(self, session_id: int, spec: AgentSpec, past: Past | None) -> dict:
        """What a session takes from earlier ones, and tells the next."""
        return {
            "conversation": past.conversation if past is not None else None,
            "on_prompt": lambda conversation, text: self._prompted(session_id, conversation, text),
            "preferred": self._preferences.of(spec.name),
            "chosen": dict(self._chosen),
            "on_picked": functools.partial(self._preferences.picked, spec.name),
        }

    def _read_unsaved(self, path: Path) -> str | None:
        read = self._read_file  # of the window there is now, if any
        return read(path) if read is not None else None

    def _write_unsaved(self, path: Path, text: str, seen: str | None) -> bool | None:
        write = self._write_file
        return write(path, text, seen) if write is not None else None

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
                _stop_mcp(url)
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

    def lead(self, id: int, parent: int, base: str = "") -> None:
        """`id` is the sub-agent of `parent`: the windows show it under that one, and where its work began."""
        with self._lock:
            running, leader = self._running[id], self._running[parent]
            running.parent = parent
        self._emit(id, Led(parent, leader.spec.title, base))

    def tell(self, id: int, event: object) -> None:
        """An event of that session that Candide makes, not its agent: the windows show it as the agent's."""
        self._emit(id, event)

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
        with self._telling, self._lock:  # a question is registered and told in one step
            all_waiting = self._approvals.pop(id, [])
            self._approvals[id] = [waiting for waiting in all_waiting if waiting.always]
            answered = [waiting for waiting in all_waiting if not waiting.always and not waiting.future.done()]
            for waiting in answered:
                waiting.future.set_result("auto")
        for waiting in answered:
            self._emit(id, Answered(approval_key(waiting.id), "auto-approved"))

    def stop(self, id: int) -> None:
        with self._telling, self._lock:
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
        return _merge(self._root_of(running), running.worktree)

    def discard(self, id: int) -> tuple[bool, str]:
        running = self.get(id)
        if running.worktree is None:
            return False, "not a worktree session"
        self.stop(id)
        return remote.discard(self._root_of(running), running.worktree)

    def _root_of(self, running: Running) -> Path:
        return running.root or self._core.workspace.root

    def merge_leftover(self, wt: AgentWorktree) -> tuple[bool, str]:
        self._refuse_owned(wt)
        return _merge(self._core.workspace.root, wt)

    def discard_leftover(self, wt: AgentWorktree) -> tuple[bool, str]:
        self._refuse_owned(wt)
        return remote.discard(self._core.workspace.root, wt)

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
            self._unfollow()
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
        with self._lock:
            running = self._running.get(session_id)
        if not isinstance(event, (TurnEnded, SessionEnded)):
            self._emit(session_id, event)
            if isinstance(event, ToolCall) and running is not None:
                self._tool_told(running, event)
            if isinstance(event, OptionsChanged) and running is not None and running.machine is None:  # another machine's may differ
                self._offers.heard(running.spec.name, event.options)
            return
        if isinstance(event, TurnEnded) and running is not None and running.stopping:
            event = TurnEnded("cancelled")
        elif isinstance(event, TurnEnded) and running is not None and running.interrupted:
            event = TurnEnded(INTERRUPTED if running.waiting else "cancelled")  # the user may have taken it back
        self._tell(session_id, event)
        if running is not None and running.machine is not None and isinstance(event, TurnEnded):
            threading.Thread(target=_bring, args=(running,), name="candide-agent-files", daemon=True).start()
        following = self._turn_over(running, event) if running is not None else None
        if following is not None:
            self._send(running, following)
        self._notify(session_id, event)  # last: who waits for the turn's end sees whether another began

    def _turn_over(self, running: Running, event: object) -> Waiting | None:
        """The message to send next; none when the user stopped the agent or it failed: they decide then."""
        with self._lock:
            went_well = isinstance(event, TurnEnded) and event.went_well
            following = running.waiting.pop(0) if went_well and running.waiting else None
            running.busy = following is not None
            return following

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
            if running.mcp_url:
                _stop_mcp(running.mcp_url)
        if running.core is not self._core:
            running.core.close()

    def _emit(self, session_id: int, event: object) -> None:
        self._tell(session_id, event)
        self._notify(session_id, event)

    def _tell(self, session_id: int, event: object) -> None:
        """Keeps the event for the next window and tells the one there is."""
        with self._telling:
            running = self._running.get(session_id)
            if running is not None and not isinstance(event, WaitingChanged):
                running.talk.add(event)
                running.quiet.heard(event)
            for listener in (self._on_event, *self._followers):
                if listener is not None:
                    _call(listener, session_id, event)

    def _notify(self, session_id: int, event: object) -> None:
        with self._lock:
            observers = list(self._observers)
        for observer in observers:
            _call(observer, session_id, event)

    def _approve(self, session_id: int, info, arguments: dict) -> bool | str:
        notice_auto = False
        refusal = None
        waiting = None
        shown = info.shown(arguments)
        with self._telling:
            with self._lock:
                running = self._running.get(session_id)
                if running is None or running.ended or running.session is None:
                    refusal = "the session ended"
                elif running.session.auto and not info.insists(arguments):
                    notice_auto = True
                else:
                    waiting = _Approval(next(self._approval_ids), info.name, info.insists(arguments))
                    self._approvals.setdefault(session_id, []).append(waiting)
            if waiting is not None:
                question = ApprovalAsk(waiting.id, info.name, shown)
                self._tell(session_id, question)
        if waiting is None:
            if notice_auto:
                self._emit(session_id, Notice(f"auto-approved {info.name}"))
                return True
            return refusal

        self._notify(session_id, question)
        result = waiting.future.result()
        self._forget_approval(session_id, waiting)
        if result is True:
            self._emit(session_id, Notice(f"allowed {info.name}"))
            return True
        if result is False:
            self._emit(session_id, Notice(f"denied {info.name}"))
            return False
        if result == "auto":
            return True
        return str(result)

    def _forget_approval(self, session_id: int, answered: _Approval) -> None:
        with self._lock:
            group = self._approvals.get(session_id)
            if group:
                self._approvals[session_id] = [
                    entry for entry in group if entry is not answered
                ]
                if not self._approvals[session_id]:
                    self._approvals.pop(session_id, None)

    def _resolve_approvals(self, approvals, value: str) -> None:
        with self._lock:
            for waiting in approvals:
                if not waiting.future.done():
                    waiting.future.set_result(value)


def _stop_mcp(url: str) -> None:
    from candide.mcp_server import stop_mcp

    stop_mcp(url)


def _merge(root: Path, wt: AgentWorktree) -> tuple[bool, str]:
    try:
        remote.bring(root, wt)
    except SshError as error:
        return False, f"{error}. Review shows what was brought here before: Keep all takes it"
    return worktree.merge(root, wt, wt.name)


def _bring(running: Running) -> None:
    """The agent's files, while its machine can be reached."""
    try:
        remote.bring(running.root, running.worktree)
    except (OSError, RuntimeError) as error:
        _LOGGER.warning("the files of %s are not brought here: %s", running.worktree.name, error)


def _call(callback: Callable[[int, object], None], session_id: int, event: object) -> None:
    try:
        callback(session_id, event)
    except Exception:
        _LOGGER.exception("agent session event listener failed")


def _to_install(spec: AgentSpec, command: list[str] | AgentMissing) -> bool:
    """Missing, or another version than Candide asks for: one installed by an older Candide stays until then."""
    return isinstance(command, AgentMissing) or not npm.as_asked(spec.npm)
