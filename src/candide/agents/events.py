from dataclasses import dataclass


@dataclass(frozen=True)
class Diff:
    path: str
    old: str | None
    new: str


@dataclass(frozen=True)
class UserMessage:
    """A prompt of the past, replayed when a conversation is continued."""

    text: str


@dataclass(frozen=True)
class MessageChunk:
    text: str


@dataclass(frozen=True)
class ThoughtChunk:
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    title: str
    kind: str
    status: str
    paths: tuple[str, ...]
    diffs: tuple[Diff, ...]


@dataclass(frozen=True)
class PermissionAsk:
    id: int
    title: str
    options: tuple[tuple[str, str, str], ...]
    auto: bool
    chosen: str | None = None


@dataclass(frozen=True)
class TurnEnded:
    stop_reason: str


@dataclass(frozen=True)
class SessionEnded:
    message: str


@dataclass(frozen=True)
class Notice:
    text: str
    key: str = ""  # a later notice with the same key replaces this one in the transcript
