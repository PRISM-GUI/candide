"""The manager agent: a session of the window's own process, in a folder of Candide's, whose only tools from
Candide are the projects.* commands. It has the face of a `Link`, so that the window treats it as one."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from candide.agents.attachments import Attached, handed
from candide.agents.events import Option, OptionsChanged, WaitingChanged
from candide.agents.history import History, Past
from candide.agents.known_options import KnownOptions, offered_anywhere
from candide.agents.preferences import Preferences
from candide.agents.project_agent import ProjectAgent
from candide.agents.project_calls import project_calls
from candide.agents.sessions import Sessions, general_preferences
from candide.core.agents import AgentSpec
from candide.core.commands import Commands
from candide.core.core import CodeModel, Core, Documents, Facts, Languages, Panels, Workspace
from candide.core.trust import Trust, user_state
from candide.manager.link import NEWS, Picture, picture_of
from candide.manager.news import said_by_user
from candide.manager.project_list import MANAGER, Project

_LOGGER = logging.getLogger(__name__)


def manager_project(agent: str) -> Project:
    return Project((user_state() / "manager" / "home").resolve(), agent, MANAGER)


@dataclass(eq=False)
class _Wanted:
    agent: str
    conversation: str | None = None  # as `Manager.use` has it


class Manager:
    def __init__(
        self,
        project: Project,
        tell: Callable[..., None],
        commands: Callable[[Core], None],
        agents: list[AgentSpec] | None = None,
    ):
        """`tell` as a `Link`'s. `commands(core)` adds what it can do."""
        self.project = project
        self.picture = Picture()
        self.began = False  # it was written to, and answers since this window opened
        self.closed = threading.Event()  # nothing of it is left
        self._tell_all = tell
        self._closing = False
        self._starting = False
        self._looking = threading.Lock()
        self._core = _bare_core(project.folder)
        commands(self._core)
        kept = project.folder / ".candide"
        self._history = History(kept / "agents.json", said_by_user)
        self._known = KnownOptions(kept / "known-options.json", before=offered_anywhere())
        self._chosen: dict[str, str | bool] = {}  # by category, while none runs
        self._preferences = Preferences(kept / "agent-options.json", before=general_preferences())
        self._sessions = Sessions(
            self._core, agents=agents, history=self._history, own_folder=True, preferences=self._preferences, chosen=self._chosen,
        )
        self._wanted = _Wanted(project.agent)
        self._started: _Wanted | None = None
        self._agent = ProjectAgent(self._sessions)
        self._calls = project_calls(self._core, self._sessions, self._agent)
        self._work = ThreadPoolExecutor(1, "candide-manager-agent")
        self._quick = ThreadPoolExecutor(1, "candide-manager-agent-quick")
        self._joined = False
        self._sessions.follow(self._happened, self._happened)
        self._sessions.observe(lambda _id, event: isinstance(event, (*NEWS, WaitingChanged)) and self._look())

    def send(self, text: str, id: str, attached: Sequence[Attached] = ()) -> None:
        self._work.submit(self._send, text, id, attached)

    def wake(self, prompt: str) -> None:
        """Nothing when it does not run: only the user starts it."""
        self._quick.submit(self._wake, prompt)

    def _wake(self, prompt: str) -> None:
        try:
            woken = self.began and self._agent.state()["id"] is not None and self._calls["send"](prompt)
        except Exception:
            _LOGGER.info("the manager agent was not woken", exc_info=True)
            woken = False
        if not woken:
            self._tell("unwoken")
        self._look()

    def deliver_now(self) -> None:
        self._quick.submit(self._try, self._calls["deliver_now"])

    def take_back(self) -> None:
        self._quick.submit(self._try, self._take_back)

    def answer(self, question: dict, option: str) -> None:
        which = {name: question[name] for name in ("session", "kind")}
        self._quick.submit(self._try, lambda: self._calls["answer"](**which, question=question["id"], option=option))

    def stop_turn(self) -> None:
        self._quick.submit(self._try, self._calls["stop_turn"])

    def set_auto(self, on: bool) -> None:
        self._quick.submit(self._try, lambda: self._calls["set_auto"](on))

    def use(self, agent: str, conversation: str | None = None) -> None:
        """Another agent or conversation, from the next message on: `conversation` is one of `past`, "" for a new
        one, None for the agent's last."""
        self.project = replace(self.project, agent=agent)
        self._wanted = _Wanted(agent, conversation)
        self._chosen.clear()
        self._quick.submit(self._try, self._end_other)

    def past(self, agent: str) -> list[Past]:
        """Its conversations, the newest first, the one that runs among them."""
        return [past for past in self._history.entries() if past.agent == agent]

    def known_options(self) -> tuple[Option, ...]:
        """What its agent offered last, here or in any session, for while it does not run; the values are those it begins with."""
        begins = {**self._preferences.of(self.project.agent), **self._chosen}
        return tuple(_with_value(option, begins.get(option.category)) for option in self._known.of(self.project.agent))

    def set_option(self, option: str, value: str | bool) -> None:
        """What the agent says of it comes as an event, the old value when it refuses. The next one has it when none runs."""
        self._quick.submit(self._try, lambda: self._set_option(option, value))

    def _set_option(self, option: str, value: str | bool) -> None:
        if self._agent.state()["id"] is not None:
            self._sessions.get(self._agent.at_work()).session.set_option(option, value)
            return
        agent = self.project.agent
        category = self._known.choose(agent, option, value)
        self._chosen[category] = value
        self._preferences.picked(agent, category, value)
        self._tell("options")

    def close(self) -> None:
        """Does not wait: the process ends once its agent did."""
        if self._closing:
            return
        self._closing = True
        self._work.shutdown(wait=False, cancel_futures=True)
        self._quick.shutdown(wait=False, cancel_futures=True)
        threading.Thread(target=self._close, name="candide-manager-agent-close").start()

    def _close(self) -> None:
        try:
            self._sessions.close()
            self._core.close()
        finally:
            self.closed.set()

    def _send(self, text: str, id: str, attached: Sequence[Attached]) -> None:
        self._starting = True
        self._look()
        try:
            if not self._joined:
                self._joined = True
                self._tell("joined")
                self._tell("followed")
            self._start()
            self.began = True
            if not self._calls["send"](text, attached=handed(attached)):
                raise RuntimeError("its agent has ended")
            self._tell("sent", id)
        except Exception as error:
            _LOGGER.info("the manager agent did not get a message", exc_info=True)
            self._tell("unsent", id, str(error))
        finally:
            self._starting = False
            self._look()

    def _start(self) -> None:
        """The one wanted, again when the user takes another while it starts."""
        while True:
            self._end_other()
            wanted = self._started = self._wanted
            try:
                self._agent.start(wanted.agent, conversation=wanted.conversation)
            finally:
                wanted.conversation = None  # it is the last one now, or gone: the next start takes the last one up
            if wanted is self._wanted:
                return

    def _take_back(self) -> None:
        text = self._calls["take_back"]()
        if text is not None:
            self._tell("taken", said_by_user(text))

    def _end_other(self) -> None:
        """The one that runs, when it is not the one wanted. Its id is read first: a newer one's is not ended."""
        id = self._agent.state()["id"]
        if id is not None and self._started is not self._wanted:
            self._sessions.stop(id)

    def _try(self, call: Callable[[], object]) -> None:
        try:
            call()
        except Exception as error:
            _LOGGER.info("a call of the manager agent failed", exc_info=True)
            self._tell("trouble", str(error))
        self._look()

    def _tell(self, what: str, *more: object) -> None:
        if not self._closing or what == "unsent":
            self._tell_all(self, what, *more)

    def _happened(self, session: int, event: object) -> None:
        if isinstance(event, OptionsChanged) and event.options:
            self._chosen.clear()  # it has them
            with contextlib.suppress(RuntimeError):  # it closes
                self._quick.submit(self._known.heard, self._started.agent, event.options)
        self._tell("event", session, event, False)

    def _look(self) -> None:
        with self._looking:  # the last one to look is the last one to tell
            now = self._seen()
            if now != self.picture:
                self.picture = now
                self._tell("picture")

    def _seen(self) -> Picture:
        state = self._calls["state"]()
        if state["agent"]["id"] is None:
            return Picture("starting" if self._starting else "not started")
        seen = picture_of(state, self._calls["questions"]())
        return replace(seen, waiting=tuple(text for each in seen.waiting if (text := said_by_user(each))))


def _with_value(option: Option, value: str | bool | None) -> Option:
    return replace(option, value=value) if any(value == each.value for each in option.values) else option


def _bare_core(folder: Path) -> Core:
    """With no plugin, hence no tool: this folder is no project."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".candide").mkdir(exist_ok=True)
    folder.chmod(0o700)
    Trust().distrust(folder)  # Candide trusted it once: a repository its agent clones here is a stranger's
    languages, workspace = Languages.load_builtin(), Workspace(folder)
    documents = Documents(languages, workspace)
    return Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)
