"""The agent of a review: its session, what the user tells it in a conversation, and its answers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from candide.agents.conversation import Waiting
from candide.agents.events import MessageChunk, Prompted, SessionEnded, ToolCall, TurnEnded
from candide.agents.review_prompt import ReviewTask, review_task, talk_prompt
from candide.plugins.change_review import AGENT, MOST_IN_A_MESSAGE, ChangeReview, Talk


@dataclass
class _Turn:
    """The one running, when it began with words of a conversation."""

    talk_id: int
    answers: int  # the agent's there when it began
    words: list[str] = field(default_factory=list)  # said since its last tool call


class ReviewAgent:
    def __init__(self, window, review: ChangeReview, on_state: Callable[[], None]):
        """`on_state` runs on the window's thread when the agent begins or ends a turn."""
        self.w, self._review, self._on_state = window, review, on_state
        self._sessions = window.core.agents
        self._key = self._name = ""
        self._sent: dict[str, int] = {}  # a prompt's text -> its conversation
        self._turn: _Turn | None = None
        self._unfollow = self._sessions.observe(self._from_thread) if self._sessions is not None else lambda: None

    @property
    def available(self) -> bool:
        return self._sessions is not None

    def stop(self) -> None:
        self._unfollow()

    def about(self, key: str, name: str) -> None:
        self._key, self._name = key, name
        self._sent, self._turn = {}, None

    def _running(self):
        if self._sessions is None or not self._key:
            return None
        mine = [each for each in self._sessions.running() if not each.ended and getattr(each.purpose, "key", "") == self._key]
        return mine[-1] if mine else None

    def state(self) -> str:
        """"" without an agent, "working" or "ready"."""
        running = self._running()
        return "" if running is None else "working" if running.busy else "ready"

    def open(self) -> None:
        """Its session in the Agents panel, or the popup that starts one."""
        running = self._running()
        if running is None:
            self.w._agents.start_for(review_task(self._key, self._name, self._review.talks()), place="folder")
        else:
            self.w._agents._select(running.id)
            self.w._reveal_panel("agents")

    def tell(self, talk: Talk) -> None:
        """What the user just said in `talk`; without an agent, one is asked for: it is told at its start."""
        running = self._running()
        if running is None:
            self.open()
            return
        text = talk_prompt(talk)
        self._sent[text] = talk.id
        self._sessions.submit(running.id, Waiting(text))

    def _from_thread(self, session_id: int, event: object) -> None:
        if isinstance(event, (Prompted, MessageChunk, ToolCall, TurnEnded, SessionEnded)):
            self.w._post(lambda: self._event(session_id, event))

    def _event(self, session_id: int, event: object) -> None:
        try:
            purpose = self._sessions.get(session_id).purpose
        except KeyError:
            return
        if not isinstance(purpose, ReviewTask) or purpose.key != self._key:
            return
        if isinstance(event, Prompted):
            talk_id = self._sent.pop(event.text, None)
            self._turn = _Turn(talk_id, self._answers(talk_id)) if talk_id is not None else None
        elif isinstance(event, MessageChunk) and self._turn:
            self._turn.words.append(event.text)
        elif isinstance(event, ToolCall) and self._turn:
            self._turn.words.clear()
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self._answer_with_its_words()
        if not isinstance(event, (MessageChunk, ToolCall)):
            self._on_state()

    def _answer_with_its_words(self) -> None:
        """An agent may answer in its chat only."""
        turn, self._turn = self._turn, None
        if turn is None or self._answers(turn.talk_id) > turn.answers:
            return
        if words := "".join(turn.words).strip():
            self._review.say(turn.talk_id, AGENT, words[-MOST_IN_A_MESSAGE:])
        else:
            self.w.status.value = "The agent stopped without an answer: see the Agents panel"

    def _answers(self, talk_id: int) -> int:
        return sum(who == AGENT for talk in self._review.talks() if talk.id == talk_id for who, _ in talk.said)
