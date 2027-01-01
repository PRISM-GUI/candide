"""The one agent of a project that a manager talks to: it works in the project's own folder, as the
session a user opens first does, and takes up its last conversation."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Iterable

from candide.agents.attachments import images_of, paths_of, taken_in
from candide.agents.conversation import Waiting
from candide.agents.events import OptionsChanged, SessionEnded
from candide.agents.history import Past
from candide.agents.sessions import Running, Sessions

_TAKES_UP_SECONDS = 60


class ProjectAgent:
    def __init__(self, sessions: Sessions):
        self._sessions = sessions
        self._starting = threading.Lock()
        self.id: int | None = None

    def start(self, agent: str, auto: bool = False, conversation: str | None = None) -> int:
        """The one at work, or its last conversation, or a new one. Waits until a past one is there.
        `conversation`: that one, "" for a new one; RuntimeError when it is gone."""
        with self._starting:
            if self._running() is None:
                past = self._past(agent, conversation)
                self.id = self._take_up(past, auto) if past is not None else None
                if self.id is None and conversation:
                    raise RuntimeError("its agent does not have that conversation any more")
                if self.id is None:
                    self.id = self._begin(agent, auto)
            return self.id

    def _begin(self, agent: str, auto: bool) -> int:
        """RuntimeError when the agent is not there, say."""
        id = self._sessions.open(agent, "folder", auto)
        running = self._sessions.get(id)
        if not running.ended:
            return id
        why = [event.message for event in running.talk.events() if isinstance(event, SessionEnded)]
        self._sessions.forget(id)
        raise RuntimeError(why[-1] if why else f"{running.spec.title} ended at once")

    def send(self, text: str, urgent: bool = False, attached: Iterable[dict] = ()) -> bool:
        """`attached`: as `handed` says them. RuntimeError when the agent would not get one of them."""
        id = self.at_work()
        session = self._sessions.get(id).session
        with_it = taken_in(attached, session.takes_images)
        if images_of(with_it) and session.takes_images is False:
            raise RuntimeError("its agent takes no pictures: save it, and attach the file")
        if paths_of(with_it) and session.is_command(text):
            raise RuntimeError("a command of the agent takes no files: send them with words of your own")
        return self._sessions.submit(id, Waiting(text, paths_of(with_it), images_of(with_it), with_it), bool(urgent))

    def deliver_now(self) -> None:
        self._sessions.deliver_now(self.at_work())

    def take_back(self) -> str | None:
        """The last message that waits for the turn to end, which then does not go."""
        message = self._sessions.take_back(self.id) if self._running() is not None else None
        return message.text if message is not None else None

    def stop_turn(self) -> None:
        if self._running() is not None:
            self._sessions.cancel(self.id)

    def state(self) -> dict:
        running = self._running()
        if running is None:
            return {"id": None, "agent": "", "busy": False, "waiting": [], "auto": False, "ended": True}
        return {
            "id": running.id,
            "agent": running.spec.title,
            "busy": running.busy,
            "waiting": [message.text for message in self._sessions.waiting(running.id)],
            "auto": running.session.auto,
            "ended": False,
        }

    def at_work(self) -> int:
        """Its session's id; RuntimeError without one."""
        if self._running() is None:
            raise RuntimeError("no agent works on this project")
        return self.id

    def _running(self) -> Running | None:
        """None too once the user closed it in a window."""
        running = next((each for each in self._sessions.running() if each.id == self.id), None)
        return None if running is None or running.ended or running.session is None else running

    def _past(self, agent: str, conversation: str | None) -> Past | None:
        """The last one, or `conversation`."""
        mine = [past for past in self._sessions.past() if past.agent == agent and past.place == "folder"]
        return next((past for past in mine if conversation in (None, past.conversation)), None)

    def _take_up(self, past: Past, auto: bool) -> int | None:
        """None when the agent does not have that conversation any more."""
        heard: queue.SimpleQueue[tuple[int, object]] = queue.SimpleQueue()
        unsubscribe = self._sessions.observe(lambda id, event: heard.put((id, event)))
        try:
            id = self._sessions.resume(past, auto)
            if _is_there(id, heard):
                return id
        finally:
            unsubscribe()
        self._sessions.forget(id)
        return None


def _is_there(id: int, heard: queue.SimpleQueue) -> bool:
    """Whether the session has its conversation: its options come once it is loaded."""
    end = time.monotonic() + _TAKES_UP_SECONDS
    while (left := end - time.monotonic()) > 0:
        try:
            whose, event = heard.get(timeout=left)
        except queue.Empty:
            return False
        if whose == id and isinstance(event, (OptionsChanged, SessionEnded)):
            return isinstance(event, OptionsChanged)
    return False
