"""What is left of a session for the next window: all it said and was told, and the messages that wait."""

from __future__ import annotations

import dataclasses
import itertools
import pathlib
from dataclasses import dataclass, field

from candide.agents.events import (
    Answered,
    ApprovalAsk,
    Commands,
    MessageChunk,
    OptionsChanged,
    PermissionAsk,
    PromptImage,
    Quota,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
    Usage,
    approval_key,
    permission_key,
)

_LAST_ONLY = (OptionsChanged, Commands, Usage, Quota)
_CHUNKS = (MessageChunk, ThoughtChunk)


@dataclass(frozen=True)
class Attached:
    """What goes with a prompt, as its window shows it."""

    name: str
    image: PromptImage | None = None  # sent as a picture
    path: pathlib.Path | None = None  # else sent as this path


@dataclass(frozen=True)
class Waiting:
    """A message written while the agent worked: it goes when the turn ends."""

    text: str
    files: list[tuple[pathlib.Path, str]] = field(default_factory=list)
    images: list[PromptImage] = field(default_factory=list)
    attached: list[Attached] = field(default_factory=list)  # what went with the prompt, as its window had it: given back with it


class Conversation:
    """One session's events, in order. simplify: a very long session is kept whole, in memory; drop the
    oldest, with a line that says so, if one ever weighs."""

    def __init__(self) -> None:
        self._events: list[object] = []
        self._last: dict[type, object] = {}
        self._tools: dict[str, int] = {}  # a tool call's id -> its newest state's place in _events

    def add(self, event: object) -> None:
        if isinstance(event, _LAST_ONLY):
            self._last[type(event)] = event
            return
        if isinstance(event, ToolCall):
            older = self._tools.get(event.id)
            if older is not None and event.diffs:  # its place still matters to the chat; its diffs are heavy, and told again
                self._events[older] = dataclasses.replace(self._events[older], diffs=())
            self._tools[event.id] = len(self._events)
        self._events.append(event)

    def open_questions(self) -> list[PermissionAsk | ApprovalAsk]:
        """What the user has not answered yet."""
        asked: dict[str, PermissionAsk | ApprovalAsk] = {}
        for event in self._events:
            match event:
                case PermissionAsk(auto=False):
                    asked[permission_key(event.id)] = event
                case PermissionAsk():
                    asked.pop(permission_key(event.id), None)
                case ApprovalAsk():
                    asked[approval_key(event.id)] = event
                case Answered():
                    asked.pop(event.key, None)
                case TurnEnded():  # it took the agent's own questions with it
                    asked = {key: each for key, each in asked.items() if isinstance(each, ApprovalAsk)}
                case SessionEnded():
                    asked = {}
        return list(asked.values())

    def events(self) -> list[object]:
        """Telling them to a new view gives the same chat; pieces of one text come joined."""
        told: list[object] = []
        for kind, run in itertools.groupby(self._events, key=type):
            told += [kind("".join(chunk.text for chunk in run))] if kind in _CHUNKS else run
        return [*told, *self._last.values()]
