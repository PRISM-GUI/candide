"""One project's conversations as the manager's window follows them, and what of them goes to its chat."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from candide.agents.events import Prompted
from candide.manager.chat import Turns, Words, unseen
from candide.ui.agents_window import SessionView


@dataclass
class _Session:
    view: SessionView
    turns: Turns
    prompted: bool = False  # before that, the agent replays what it takes up
    past: list[Words] = field(default_factory=list)
    live: list[Words] = field(default_factory=list)
    met: bool = False  # `past` was compared with the chat
    asked: str = ""  # its first prompt: what a worker was given to do


class Talk:
    def __init__(self, read: Callable[[str], str] = str) -> None:
        """`read`: what the user wrote of a prompt, nothing when Candide wrote it."""
        self._read = read
        self._sessions: dict[int, _Session] = {}
        self._told = False  # all that was said before
        self._apart = False
        self._left: set[int] = set()  # sessions the user has done with: they may still tell of their end
        self._agent: int | None = None  # the project agent's session: the only one the chat tells

    def joined(self) -> None:
        """Everything is about to be told again."""
        self._sessions, self._agent, self._told = {}, None, False

    def another(self) -> None:
        """The conversation told next is not the chat's: what was said there stays there."""
        self._apart = True

    def leave(self, agent: int | None) -> None:
        """The project agent's conversation, in session `agent`, is no longer shown nor heard."""
        for id in {agent, self._agent} - {None}:
            self._left.add(id)
            self._sessions.pop(id, None)
        self._agent = None

    def followed(self) -> None:
        self._told = True

    @property
    def view(self) -> SessionView | None:
        """The project agent's conversation."""
        session = self._sessions.get(self._agent)
        return session.view if session is not None else None

    def others(self, agent: int | None) -> list[tuple[int, SessionView, str]]:
        """The sessions of the project's other agents, its workers, with what each was first asked. `agent`: the
        project agent's session."""
        return [(id, each.view, each.asked) for id, each in self._sessions.items() if id not in (agent, self._agent)]

    def session(self, id: int) -> SessionView | None:
        found = self._sessions.get(id)
        return found.view if found is not None else None

    def add(self, id: int, event: object, past: bool) -> None:
        if id in self._left:
            return
        session = self._sessions.setdefault(id, _Session(SessionView(id, "", "folder", ""), Turns(self._read)))
        session.view.apply(event, None if past else time.time())
        words = session.turns.add(event)
        if isinstance(event, Prompted):
            session.asked = session.asked or event.text
            self._keep(session, words[:-1], past)
            session.prompted = True
            words = words[-1:]
        self._keep(session, words, past)

    @staticmethod
    def _keep(session: _Session, words: list[Words], past: bool) -> None:
        (session.past if past or not session.prompted else session.live).extend(words)

    def news(self, agent: int | None, saved: list[Words], sent: list[str]) -> list[Words]:
        """What the chat, which has `saved`, does not have yet. `agent`: the project agent's session.
        `sent`: messages the chat does not know the fate of."""
        self._agent = agent if agent is not None else self._agent
        session = self._sessions.get(self._agent)
        if session is None or not self._told:
            return []
        if not session.met and not session.prompted:
            session.past += session.turns.rest()  # an agent does not say that its last turn, taken up, ended
        missed = [] if session.met or self._apart else unseen(saved, session.past, sent)
        self._apart = False
        live, session.live, session.met = session.live, [], True
        return [*missed, *live]
