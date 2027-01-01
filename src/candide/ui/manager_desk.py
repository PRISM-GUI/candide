"""Between the manager's window and its agent: what the projects.* commands do to the window's list and chat,
and what of the projects the agent is told, and woken for. All on the logic thread but `run` and `changes`."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING

from candide.agents.events import INTERRUPTED, Prompted, SessionEnded, TurnEnded
from candide.manager.chat import Report
from candide.manager.news import BY_MANAGER, News
from candide.manager.project_commands import Status

if TYPE_CHECKING:
    from candide.ui.manager_window import ManagerWindow, _Followed

_RUN_SECONDS = 10.0
_DIFF_SECONDS = 50.0  # an MCP client gives up on a tool after about a minute
_WAKE_SECONDS = 0.5  # what happens together is told together


class ManagerDesk:
    def __init__(self, window: ManagerWindow):
        self._window = window
        self.news = News()
        self._wake_later: threading.Timer | None = None
        self._said_tired = False

    # What the commands ask

    def run[T](self, call: Callable[[], T]) -> T:
        done: Future[T] = Future()

        def on_logic_thread() -> None:
            if not done.set_running_or_notify_cancel():
                return  # nobody waits for it: it is asked again, and must not be done twice
            try:
                done.set_result(call())
            except Exception as error:
                done.set_exception(error)

        self._window.post(on_logic_thread)
        end = time.monotonic() + _RUN_SECONDS
        while not self._window.is_closed and time.monotonic() < end:
            with contextlib.suppress(TimeoutError):
                return done.result(min(0.5, _RUN_SECONDS))
        if done.cancel():
            raise RuntimeError("the manager's window does not answer: it may be closing")
        return done.result()

    def projects(self) -> list[Status]:
        return [self._status(each) for each in self._window.followed()]

    def _status(self, project: _Followed) -> Status:
        picture = project.link.picture
        held = len(picture.waiting) if picture.how == "idle" and project.work is None else 0
        given = project.work is not None or project.over is not None or project.sending or (not held and self._window.is_waiting(project))
        how = "working" if given and picture.how in ("not started", "idle", "starting", "not trusted") else picture.how
        return Status(
            project.project.name, project.folder, project.project.agent, how,
            0 if held else len(picture.waiting), held, picture.window, picture.auto,
        )

    def send(self, name: str, text: str, approved: bool, urgent: bool = False, as_user: bool = False) -> None:
        """`as_user`: they read and accepted it."""
        if self._window.is_leaving:
            raise RuntimeError("the user is stopping the projects")
        if not self.news.sends():
            self._say_tired("it wrote to the projects many times")
            raise RuntimeError("too many messages without a word from the user: end your turn and tell them where the work is")
        self._window.send(self._window.named(name), text if as_user else BY_MANAGER + text, if_it_asks=not approved, urgent=urgent)

    def report(self, name: str, turn: int) -> Report:
        return self._window.report(self._window.named(name), turn)

    def known(self, name: str) -> list[str]:
        return self.news.known(name)

    def changes(self, name: str) -> str:
        """Not on the logic thread: it waits for the project."""
        return self.run(lambda: self._window.named(name).link.changes()).result(_DIFF_SECONDS) or "it changed nothing"

    def stop(self, name: str) -> None:
        self._window.named(name).link.stop()

    def agents(self) -> dict[str, str]:
        return self._window.agents()

    def add(self, folder: Path, agent: str) -> None:
        self._window.add_project(folder, agent)

    # What happens

    def user_wrote(self, project: _Followed | None = None, text: str = "") -> None:
        """In this window; to `project`, else to the manager."""
        self.news.user_spoke()
        self._said_tired = False
        if project is not None:
            self.news.note(f"the user wrote to {project.project.name}: {text}")

    def happened(self, project: _Followed, session: int, event: object, ours: bool, past: bool) -> None:
        """`ours`: a prompt that was sent from this window. `past`: it is told again."""
        if past:
            if isinstance(event, Prompted):
                project.before[session] = event.text
            elif isinstance(event, (TurnEnded, SessionEnded)) and not _goes_on(event):
                project.before[session] = event
            return
        self._take_up(project)
        if isinstance(event, Prompted):
            if ours:
                project.work = session
            elif session == project.link.picture.session:
                self.news.note(f"the user wrote to {project.project.name} in its own window: {event.text}")
        elif isinstance(event, (TurnEnded, SessionEnded)) and session == project.work and not _goes_on(event):
            project.work, project.over = None, _failure(event)

    def _take_up(self, project: _Followed) -> None:
        """What went on, or ended, while this window was closed or its connection lost."""
        before, project.before = project.before, {}
        if project.work is not None:
            last = before.get(project.work)
            if isinstance(last, (TurnEnded, SessionEnded)):
                project.work, project.over = None, _failure(last)
            return
        last = before.get(project.link.picture.session)
        if isinstance(last, str) and (last.startswith(BY_MANAGER) or self._window.sent_from_here(project, last)):
            project.work = project.link.picture.session

    def told(self, project: _Followed) -> None:
        """The chat has all that is known of `project`."""
        if project.link.picture.session is not None and project.link.picture.how != "not answering":
            self._take_up(project)
        name, questions = project.project.name, project.link.picture.questions
        if project.over is not None and project.link.picture.session is not None:
            held = len(project.link.picture.waiting) if project.over else 0
            more = f"; {held} more message{'s' if held > 1 else ''} to it held until something is sent" if held else ""
            newest = self._window.report(project).newest
            self.news.ended(name, self._window.report(project, newest).said, f"{project.over}{more}", newest)
            project.over = None
        keyed = {(each["session"], each["kind"], each["id"]): each for each in questions}
        project.asked &= keyed.keys()
        self.news.answered(name, but=keyed.keys())
        for key, question in keyed.items() if project.work is not None else ():
            if key not in project.asked:
                project.asked.add(key)
                self.news.asks(name, self._window.asked_by(question), key)
        self.wake_soon()

    def lost(self, project: _Followed, why: str) -> None:
        """A message to it, or itself."""
        self.news.lost(project.project.name, why)
        self.wake_soon()

    # Waking it

    def wake_soon(self) -> None:
        if self._wake_later is None and self.news.pressing and self._can_wake():
            self._wake_later = threading.Timer(_WAKE_SECONDS, lambda: self._window.post(self._wake))
            self._wake_later.daemon = True
            self._wake_later.start()

    def _can_wake(self) -> bool:
        manager = self._window.manager
        return manager.link.began and manager.link.picture.how == "idle" and not manager.sending and not self._window.is_leaving

    def _wake(self) -> None:
        self._wake_later = None
        if not self._can_wake() or not self.news.pressing:
            return
        if self.news.tired:
            return self._say_tired("it was woken many times in a row")
        self._window.manager.link.wake(self.news.wake())

    def _say_tired(self, why: str) -> None:
        if not self._said_tired:
            self._said_tired = True
            self._window.say_of_manager(f"{why}, and stops: write to it to go on")

    def close(self) -> None:
        if self._wake_later is not None:
            self._wake_later.cancel()


def _goes_on(event: TurnEnded | SessionEnded) -> bool:
    """With a message that was given meanwhile."""
    return isinstance(event, TurnEnded) and event.stop_reason == INTERRUPTED


def _failure(event: TurnEnded | SessionEnded) -> str:
    if isinstance(event, SessionEnded):
        return event.message or "its agent ended"
    return "" if event.went_well else "the user stopped it" if event.stop_reason == "cancelled" else "it ended with an error"
