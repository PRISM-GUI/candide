"""The manager's chat: what is said to the projects' agents and what they answer in the end, kept from
one opening of the manager to the next. The steps in between stay in each project's conversation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pydantic

from candide.agents.events import MessageChunk, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded, UserMessage
from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

Kind = Literal["you", "agent", "failed"]
_KEPT = 500
_LONGEST = 20_000  # characters of one entry
_MAX_BYTES = 64 * 1024 * 1024
_ENDINGS = {"cancelled": "stopped", "error": "its turn ended with an error"}


@dataclass(frozen=True)
class Said:
    project: str  # its folder
    kind: Kind
    text: str


_FILE = pydantic.TypeAdapter(list[Said])


class Turns:
    """Folds one conversation's events into what the chat shows."""

    def __init__(self) -> None:
        self._now: list[str] = []  # the words since the last tool call or thought
        self._before = ""  # those before it, for a turn that ends without more
        self._tools: set[str] = set()

    def add(self, event: object) -> list[tuple[Kind, str]]:
        if isinstance(event, MessageChunk):
            self._now.append(event.text)
        elif isinstance(event, ThoughtChunk):
            self._step()
        elif isinstance(event, ToolCall):
            if event.id not in self._tools:  # else news of one that began before these words
                self._tools.add(event.id)
                self._step()
        elif isinstance(event, (Prompted, UserMessage)):
            return [*self._answer(), ("you", _cut(event.text))]
        elif isinstance(event, TurnEnded):
            failed = _ENDINGS.get(event.stop_reason)
            return [*self._answer(), *([("failed", failed)] if failed else [])]
        elif isinstance(event, SessionEnded):
            return [*self._answer(), ("failed", _cut(event.message))]
        return []

    def _step(self) -> None:
        self._before = "".join(self._now).strip() or self._before
        self._now = []

    def _answer(self) -> list[tuple[Kind, str]]:
        self._step()
        text, self._before = self._before, ""
        self._tools.clear()
        return [("agent", _cut(text))] if text else []


def _cut(text: str) -> str:
    return text if len(text) <= _LONGEST else text[:_LONGEST] + "…"


def unseen[T](saved: Sequence[T], past: Sequence[T]) -> list[T]:
    """What `past`, a whole conversation, has after the place where `saved` ends. Nothing when they do
    not meet: a chat missing an answer is better than one told twice."""
    for end in range(len(past), 0, -1):
        same = min(end, len(saved))
        if same and list(saved[-same:]) == list(past[end - same : end]):
            return list(past[end:])
    return []


class Chat:
    def __init__(self, file: Path | None = None):
        self.file = file or user_state() / "manager" / "chat.json"
        self._entries = self._read()

    def entries(self) -> list[Said]:
        return self._entries

    def of(self, project: str) -> list[Said]:
        return [said for said in self._entries if said.project == project]

    def add(self, *said: Said) -> None:
        if not said:
            return
        self._entries = [*self._entries, *said][-_KEPT:]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, _FILE.dump_json(self._entries).decode())

    def _read(self) -> list[Said]:
        try:
            return _FILE.validate_python(read_json(self.file, _MAX_BYTES) or [])
        except pydantic.ValidationError:
            return []
