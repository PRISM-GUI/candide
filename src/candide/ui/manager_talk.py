"""One project's conversations as the manager's window follows them, and what of them goes to its chat."""

from __future__ import annotations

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


class Talk:
    def __init__(self, read: Callable[[str], str] = str) -> None:
        """`read`: what the user wrote of a prompt, nothing when Candide wrote it."""
        self._read = read
        self._sessions: dict[int, _Session] = {}
        self._told = False  # all that was said before
        self._apart = False
        self._agent: int | None = None  # the project agent's session: the only one the chat tells

    def joined(self) -> None:
        """Everything is about to be told again."""
        self._sessions, self._agent, self._told = {}, None, False

    def another(self) -> None:
        """The conversation told next is not the chat's: what was said there stays there."""
        self._apart = True

    def followed(self) -> None:
        self._told = True

    @property
    def view(self) -> SessionView | None:
        """The project agent's conversation."""
        session = self._sessions.get(self._agent)
        return session.view if session is not None else None

    def add(self, id: int, event: object, past: bool) -> None:
        session = self._sessions.setdefault(id, _Session(SessionView(id, "", "folder", ""), Turns(self._read)))
        session.view.apply(event)
        words = session.turns.add(event)
        if isinstance(event, Prompted):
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
