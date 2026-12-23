"""The agent of a review: its session, what the user tells it in a conversation, and its answers."""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass, field

from candide.agents.conversation import Waiting
from candide.agents.events import MessageChunk, Prompted, SessionEnded, ToolCall, TurnEnded
from candide.agents.review_prompt import ReviewTask, review_task, talk_prompt, waits_for_agent
from candide.plugins.change_review import AGENT, MOST_IN_A_MESSAGE, ChangeReview, Talk


@dataclass
class _Turn:
    """A session's running one."""

    prompt: str
    talk_id: int | None  # the conversation whose words began it
    answers: int = 0  # the agent's there at that time
    asked: tuple[int, ...] = ()  # the conversations the review's first prompt asks about
    words: list[str] = field(default_factory=list)  # said since its last tool call
    tools: set[str] = field(default_factory=set)


class ReviewAgent:
    """Of whichever review is shown; the turns of the others are followed too, for their answers."""

    def __init__(self, window, review: ChangeReview, on_state: Callable[[], None]):
        """`on_state` runs on the window's thread when the agent begins or ends a turn."""
        self.w, self._review, self._on_state = window, review, on_state
        self._sessions = window.core.agents
        self._key = self._name = ""
        self._local = False
        self._turns: dict[int, _Turn] = {}  # by session, from its prompt to its end
        self._later: list[tuple[str, Talk]] = []  # asked while the agent of that review started
        # in the order things happen: `observe` tells a turn's end after the prompt that follows it
        follow = self._sessions.follow if self._sessions is not None else lambda *_: lambda: None
        self._unfollow = follow(self._from_thread, functools.partial(self._from_thread, past=True))

    @property
    def available(self) -> bool:
        return self._sessions is not None

    def stop(self) -> None:
        self._unfollow()

    def about(self, key: str, name: str, local: bool = False) -> None:
        """`local`: files of the project, which the agent may be asked to fix."""
        self._key, self._name, self._local = key, name, local

    def _running(self, key: str):
        if self._sessions is None or not key:
            return None
        mine = [each for each in self._sessions.running() if not each.ended and getattr(each.purpose, "key", "") == key]
        return mine[-1] if mine else None

    def _starting(self) -> bool:
        return any(getattr(task, "key", "") == self._key for task in self.w._agents.starting)

    def state(self) -> str:
        """ "" without an agent, "working" or "ready"."""
        running = self._running(self._key)
        if running is None:
            return "working" if self._key and self._starting() else ""
        return "working" if running.id in self._turns else "ready"

    def open(self) -> None:
        """Its session in the Agents panel, or the popup that starts one."""
        running = self._running(self._key)
        if running is not None:
            self.w._agents._select(running.id)
            self.w._reveal_panel("agents")
        elif self._starting():
            self.w.status.value = "The agent is starting"
        else:
            self.w._agents.start_for(self.task(), place="folder")

    def task(self) -> ReviewTask:
        return review_task(self._key, self._name, self._review.talks(), local=self._local)

    def tell(self, talk: Talk) -> None:
        """What the user just said in `talk`; without an agent, one is asked for: it is told at its start."""
        running = self._running(self._key)
        if running is not None:
            self._send(running.id, talk)
        elif self._starting():
            self._later.append((self._key, talk))
        else:
            self.open()

    def _send(self, session_id: int, talk: Talk) -> None:
        text = talk_prompt(talk)
        self._review.sent[text] = talk.id, self._answers(talk.id)
        self._sessions.submit(session_id, Waiting(text))

    def _from_thread(self, session_id: int, event: object, past: bool = False) -> None:
        """`past`: told again to a new window; the turns that ended with none are not answered yet."""
        if isinstance(event, (Prompted, MessageChunk, ToolCall, TurnEnded, SessionEnded)):
            self.w._post(lambda: self._event(session_id, event, past))

    def _event(self, session_id: int, event: object, past: bool = False) -> None:
        try:
            purpose = self._sessions.get(session_id).purpose
        except KeyError:
            return
        if not isinstance(purpose, ReviewTask):
            return
        turn = self._turns.get(session_id)
        if isinstance(event, Prompted):
            self._turns[session_id] = self._begun(event.text, purpose, past)
            self._send_later(session_id, purpose.key)
        elif isinstance(event, MessageChunk) and turn:
            turn.words.append(event.text)
        elif isinstance(event, ToolCall) and turn and event.id not in turn.tools:  # not one's news
            turn.tools.add(event.id)
            turn.words.clear()
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self._turns.pop(session_id, None)
            if turn and isinstance(event, TurnEnded) and event.went_well:
                self._ended(turn, past)
            if turn:
                self._review.sent.pop(turn.prompt, None)
        if purpose.key == self._key and not isinstance(event, (MessageChunk, ToolCall)):
            self._on_state()

    def _begun(self, prompt: str, task: ReviewTask, past: bool) -> _Turn:
        talk_id, answers = self._review.sent.get(prompt, (None, 0))
        if talk_id is not None:
            if not past:
                answers = self._answers(talk_id)
                self._review.sent[prompt] = talk_id, answers
            return _Turn(prompt, talk_id, answers)
        return _Turn(prompt, None, asked=task.asked if prompt == task.prompt else ())

    def _send_later(self, session_id: int, key: str) -> None:
        mine = [talk for of, talk in self._later if of == key]
        self._later = [each for each in self._later if each[0] != key]
        for talk in mine:
            self._send(session_id, talk)

    def _ended(self, turn: _Turn, past: bool) -> None:
        """An agent may answer in its chat only."""
        words = "".join(turn.words).strip()
        silent = "The agent stopped without an answer: see the Agents panel"
        if turn.talk_id is None:
            if not past and any(waits_for_agent(self._review.talk(talk_id)) for talk_id in turn.asked):
                self.w.status.value = silent
        elif self._answers(turn.talk_id) == turn.answers:
            if words:
                self._review.say(turn.talk_id, AGENT, words[-MOST_IN_A_MESSAGE:])
            else:
                self.w.status.value = silent

    def _answers(self, talk_id: int) -> int:
        return sum(who == AGENT for who, _ in self._review.talk(talk_id).said)
