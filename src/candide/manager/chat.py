"""The manager's chat: what is said to the projects' agents and what they answer in the end, kept from
one opening of the manager to the next. The steps in between stay in each project's conversation."""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

import pydantic

from candide.agents.events import MessageChunk, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded, UserMessage, WentWith
from candide.core.files import read_json, write_atomic
from candide.core.trust import user_state

Kind = Literal["you", "agent", "failed", "waiting", "unsent"]  # the last two: not in the conversation, or not yet
Words = tuple[Kind, str]  # for "you", a Prompt


class Prompt(str):
    """The words of a prompt, and what went with them: another prompt of the same words may have other files."""

    attached: tuple[WentWith, ...]

    def __new__(cls, text: str, attached: tuple[WentWith, ...] = ()) -> Prompt:
        made = super().__new__(cls, text)
        made.attached = attached
        return made


_KEPT = 200  # of each project
_LONGEST = 20_000  # characters of one entry
_MAX_BYTES = 64 * 1024 * 1024
_ENDINGS = {"cancelled": "stopped", "error": "its turn ended with an error"}


@dataclass(frozen=True)
class Said:
    project: str  # its folder
    kind: Kind
    text: str
    id: str = ""  # of a message sent from here
    why: str = ""  # it was not sent
    turn: int = 0  # of its project, counted from 1 as the messages are taken up
    attached: tuple[WentWith, ...] = ()


@dataclass(frozen=True)
class Report:
    """What an agent said at the end of a turn, and how it went wrong."""

    turn: int
    said: str
    failed: str
    newest: int  # the last turn that began
    oldest: int  # that is kept


_FILE = pydantic.TypeAdapter(list[Said])


class Turns:
    """Folds one conversation's events into what the chat shows."""

    def __init__(self, read: Callable[[str], str] = str) -> None:
        """`read`: what the user wrote of a prompt."""
        self._read = read
        self._now: list[str] = []  # the words since the last tool call or thought
        self._before = ""  # those before it, for a turn that ends without more
        self._tools: set[str] = set()

    def add(self, event: object) -> list[Words]:
        if isinstance(event, MessageChunk):
            self._now.append(event.text)
        elif isinstance(event, ThoughtChunk):
            self._step()
        elif isinstance(event, ToolCall):
            if event.id not in self._tools:  # else news of one that began before these words
                self._tools.add(event.id)
                self._step()
        elif isinstance(event, (Prompted, UserMessage)):
            text = self._read(event.text)  # nothing when Candide woke the agent
            attached = getattr(event, "attached", ())
            return [*self.rest(), *([("you", Prompt(cut(text), attached))] if text or attached else [])]
        elif isinstance(event, TurnEnded):
            failed = _ENDINGS.get(event.stop_reason)
            return [*self.rest(), *([("failed", failed)] if failed else [])]
        elif isinstance(event, SessionEnded):
            return [*self.rest(), ("failed", cut(event.message))]
        return []

    def _step(self) -> None:
        self._before = "".join(self._now).strip() or self._before
        self._now = []

    def rest(self) -> list[Words]:
        """The answer so far, taken as final."""
        self._step()
        text, self._before = self._before, ""
        self._tools.clear()
        return [("agent", cut(text))] if text else []


def cut(text: str) -> str:
    return text if len(text) <= _LONGEST else text[:_LONGEST] + "…"


def unseen(saved: Sequence[Words], past: Sequence[Words], sent: Sequence[str] = ()) -> list[Words]:
    """What `past`, a whole conversation, has after the place where `saved` ends; else from the first of
    `sent`, messages nobody heard of since. The user's words say where the two meet: failures are not told
    again, and an agent may tell an answer otherwise. Nothing when they do not meet: a chat missing an
    answer is better than one told twice."""
    ours = [text for kind, text in saved if kind == "you"]
    theirs = [(index, text) for index, (kind, text) in enumerate(past) if kind == "you"]
    for end in range(len(theirs), 0, -1):
        same = min(end, len(ours))
        if same and ours[-same:] == [text for _index, text in theirs[end - same : end]]:
            return _after(saved, past, theirs[end - 1][0])
    begin = next((index for index, text in reversed(theirs) if sent and text == sent[0]), len(past))
    return list(past[begin:])


def _after(saved: Sequence[Words], past: Sequence[Words], last: int) -> list[Words]:
    """What `past` has after the message at `last`, the last one in `saved` too, and `saved` has not."""
    told = {kind for kind, _text in itertools.takewhile(lambda words: words[0] != "you", reversed(saved))}
    turn = list(itertools.takewhile(lambda words: words[0] != "you", past[last + 1 :]))
    missed = [words for words in turn if words[0] not in told and not (words[0] == "failed" and told)]
    return [*missed, *past[last + 1 + len(turn) :]]


def report(entries: Sequence[Said], turn: int = 0) -> Report:
    """Of `turn`, else of the last one that has something to read: one that just began hides nothing. `entries`: of one project."""
    turns = [said.turn for said in entries if said.turn]
    told = [said for said in entries if said.turn and said.kind in ("agent", "failed")]
    wanted = turn or max((said.turn for said in told), default=0)
    words = {kind: "\n".join(said.text for said in told if (said.kind, said.turn) == (kind, wanted)) for kind in ("agent", "failed")}
    return Report(wanted, words["agent"], words["failed"], max(turns, default=0), min(turns, default=0))


def _numbered(entries: Sequence[Said]) -> list[Said]:
    """Each in its turn. Those of an older Candide, and the new ones, get theirs."""
    at: dict[str, int] = {}
    numbered = []
    for said in entries:
        if said.kind in ("waiting", "unsent"):
            numbered.append(said)
            continue
        turn = said.turn or max(at.get(said.project, 0) + (said.kind == "you"), 1)
        at[said.project] = turn
        numbered.append(said if said.turn else replace(said, turn=turn))
    return numbered


class Chat:
    def __init__(self, file: Path | None = None):
        self.file = file or user_state() / "manager" / "chat.json"
        self.save: Callable[[list[Said]], None] = self.write  # or what hands them to another thread
        self._entries = self._read()

    def entries(self) -> list[Said]:
        return self._entries

    def of(self, project: str) -> list[Said]:
        return [said for said in self._entries if said.project == project]

    def add(self, *said: Said) -> None:
        """OSError when it cannot be saved; it is in `entries` all the same."""
        if said:
            self._keep([*self._entries, *said])

    def replace(self, id: str, by: Said | None) -> bool:
        """False without a message of that id."""
        index = next((index for index, said in enumerate(self._entries) if id and said.id == id), None)
        if index is None:
            return False
        self._keep([*self._entries[:index], *([by] if by is not None else []), *self._entries[index + 1 :]])
        return True

    def clear(self, project: str | None = None) -> None:
        """What was said in `project`, or in all of them, but the messages on their way."""
        self._keep([said for said in self._entries if said.kind == "waiting" or project not in (None, said.project)])

    def _keep(self, entries: list[Said]) -> None:
        left = Counter(said.project for said in entries)
        kept = []
        for said in _numbered(entries):
            if left[said.project] <= _KEPT:
                kept.append(said)
            left[said.project] -= 1
        self._entries = kept
        self.save(kept)

    def write(self, entries: list[Said]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, _FILE.dump_json(entries).decode())

    def _read(self) -> list[Said]:
        try:
            return _FILE.validate_python(read_json(self.file, _MAX_BYTES) or [])
        except pydantic.ValidationError:
            return []
