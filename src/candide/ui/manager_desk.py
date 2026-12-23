"""Between the manager's window and its agent: what the projects.* commands do to the window's list and chat,
and what of the projects the agent is told, and woken for. All on the logic thread but `run` and `changes`."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import TYPE_CHECKING

from candide.agents.events import Prompted, SessionEnded, TurnEnded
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
            try:
                done.set_result(call())
            except Exception as error:
                done.set_exception(error)

        self._window.post(on_logic_thread)
        try:
            return done.result(_RUN_SECONDS)
        except TimeoutError:
            raise RuntimeError("the manager's window does not answer: it may be closing") from None

    def projects(self) -> list[Status]:
        return [self._status(each) for each in self._window.followed()]

    def _status(self, project: _Followed) -> Status:
        picture = project.link.picture
        given = project.work is not None or project.over is not None or project.sending or self._window.is_waiting(project)
        how = "working" if given and picture.how in ("not started", "idle", "starting", "not trusted") else picture.how
        return Status(
            project.project.name, project.folder, project.project.agent, how, len(picture.waiting), picture.window,
        )

    def send(self, name: str, text: str) -> None:
        if self._window.is_leaving:
            raise RuntimeError("the user is stopping the projects")
        self._window.send(self._window.named(name), BY_MANAGER + text)

    def said(self, name: str) -> str:
        return self._window.last_answer(self._window.named(name))

    def known(self, name: str) -> None:
        self.news.known(name)

    def changes(self, name: str) -> str:
        """Not on the logic thread: it waits for the project."""
        return self.run(lambda: self._window.named(name).link.changes()).result(_DIFF_SECONDS) or "it changed nothing"

    def stop(self, name: str) -> None:
        self._window.named(name).link.stop()

    # What happens

    def user_wrote(self, project: _Followed | None = None, text: str = "") -> None:
        """In this window; to `project`, else to the manager."""
        self.news.user_spoke()
        self._said_tired = False
        if project is not None:
            self.news.note(f"the user wrote to {project.project.name}: {text}")

    def happened(self, project: _Followed, session: int, event: object, ours: bool) -> None:
        """`ours`: a prompt that was sent from this window."""
        if isinstance(event, Prompted):
            if ours:
                project.work = session
            elif session == project.link.picture.session:
                self.news.note(f"the user wrote to {project.project.name} in its own window: {event.text}")
        elif isinstance(event, (TurnEnded, SessionEnded)) and session == project.work:
            project.work, project.over = None, _failure(event)

    def told(self, project: _Followed) -> None:
        """The chat has all that is known of `project`."""
        name, questions = project.project.name, project.link.picture.questions
        if project.over is not None and project.link.picture.session is not None:
            self.news.ended(name, self._window.last_answer(project), project.over)
            project.over = None
        if not questions:
            project.asked.clear()
            self.news.answered(name)
        for question in questions if project.work is not None else ():
            key = (question["session"], question["kind"], question["id"])
            if key not in project.asked:
                project.asked.add(key)
                self.news.asks(name, self._window.asked_by(question))
        self.wake_soon()

    def lost(self, project: _Followed, why: str) -> None:
        project.work = project.over = None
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
            if not self._said_tired:
                self._said_tired = True
                self._window.say_of_manager("it was woken many times in a row, and stops: write to it to go on")
            return
        self._window.manager.link.wake(self.news.wake())

    def close(self) -> None:
        if self._wake_later is not None:
            self._wake_later.cancel()


def _failure(event: TurnEnded | SessionEnded) -> str:
    if isinstance(event, SessionEnded):
        return event.message or "its agent ended"
    return "" if event.went_well else f"it was {event.stop_reason}" if event.stop_reason == "cancelled" else "with an error"
