"""One project's conversations as the manager's window follows them, and what of them goes to its chat."""

from __future__ import annotations

from dataclasses import dataclass, field

from candide.agents.events import Prompted
from candide.manager.chat import Kind, Turns, unseen
from candide.ui.agents_window import SessionView

Words = tuple[Kind, str]


@dataclass
class _Session:
    view: SessionView
    turns: Turns = field(default_factory=Turns)
    prompted: bool = False  # before that, the agent replays what it takes up
    past: list[Words] = field(default_factory=list)
    live: list[Words] = field(default_factory=list)
    met: bool = False  # `past` was compared with the chat


class Talk:
    def __init__(self) -> None:
        self._sessions: dict[int, _Session] = {}
        self._agent: int | None = None  # the project agent's session: the only one the chat tells

    def joined(self) -> None:
        """Everything is about to be told again."""
        self._sessions, self._agent = {}, None

    @property
    def view(self) -> SessionView | None:
        """The project agent's conversation."""
        session = self._sessions.get(self._agent)
        return session.view if session is not None else None

    def add(self, id: int, event: object, past: bool) -> None:
        session = self._sessions.setdefault(id, _Session(SessionView(id, "", "folder", "")))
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

    def news(self, agent: int | None, saved: list[Words]) -> list[Words]:
        """What the chat, which has `saved`, does not have yet. `agent`: the project agent's session."""
        self._agent = agent if agent is not None else self._agent
        session = self._sessions.get(self._agent)
        if session is None:
            return []
        missed = [] if session.met else unseen(saved, session.past)
        live, session.live, session.met = session.live, [], True
        return [*missed, *live]
