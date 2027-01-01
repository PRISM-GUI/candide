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
class WentWith:
    """A file or a picture that went with a prompt, as the chat names it. Not its bytes: every window gets each event."""

    name: str
    path: str = ""  # "" for a picture that was pasted


@dataclass(frozen=True)
class Prompted:
    """A prompt the agent got, from the user or from a manager agent: it works on it from now on."""

    text: str
    at: str = ""  # the time it went, as 14:02; "" when not known
    attached: tuple[WentWith, ...] = ()


@dataclass(frozen=True)
class Led:
    """Another agent started this one, with agents.start: it answers to that one, and ends with it."""

    by: int  # that agent's session
    title: str  # its name, as "Claude"
    base: str = ""  # where its work began, as "from the leader's work (1a2b3c4)"


@dataclass(frozen=True)
class ApprovalAsk:
    """The agent wants to run a command that changes something: the user allows it or not."""

    id: int
    command: str
    arguments: dict


@dataclass(frozen=True)
class Answered:
    """A question the user answered. `key`: permission_key or approval_key of its id."""

    key: str
    text: str  # "chose Allow once", "allowed", "denied"


@dataclass(frozen=True)
class WaitingChanged:
    """The messages that wait for the end of the turn are not the same any more."""


def permission_key(id: int) -> str:
    return f"permission-{id}"


def approval_key(id: int) -> str:
    return f"approval-{id}"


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
    command: str = ""  # of a shell command the agent runs
    description: str = ""  # what the agent says that command is for
    output: str = ""  # what the command printed, its end when it printed much


@dataclass(frozen=True)
class PermissionAsk:
    id: int
    title: str
    options: tuple[tuple[str, str, str], ...]
    auto: bool
    chosen: str | None = None
    tool: str = ""  # the call it is asked for: one line in the chat, which says what it does now


INTERRUPTED = "interrupted"  # a turn that Candide stopped to hand over a message, with which the next one begins


@dataclass(frozen=True)
class TurnEnded:
    stop_reason: str

    @property
    def went_well(self) -> bool:
        """Neither stopped by the user nor failed."""
        return self.stop_reason not in ("cancelled", "error")


@dataclass(frozen=True)
class SessionEnded:
    message: str


@dataclass(frozen=True)
class PromptImage:
    """A picture sent with a prompt: the bytes of an image file."""

    mime: str
    data: bytes


@dataclass(frozen=True)
class Notice:
    text: str
    key: str = ""  # a later notice with the same key replaces this one in the transcript


@dataclass(frozen=True)
class OptionValue:
    value: str | bool
    name: str


@dataclass(frozen=True)
class Option:
    """A setting of the agent's own: its model, effort, mode… `category` says which, "" if it doesn't."""

    id: str
    name: str
    category: str
    value: str | bool
    values: tuple[OptionValue, ...]


@dataclass(frozen=True)
class OptionsChanged:
    """Every option, after any change: picking a model can change which efforts there are."""

    options: tuple[Option, ...]


@dataclass(frozen=True)
class Usage:
    """How full the conversation is, in tokens, and what the session cost so far."""

    used: int
    size: int
    cost: float | None
    currency: str


@dataclass(frozen=True)
class Limit:
    label: str
    used_percent: float
    resets_at: float | None


@dataclass(frozen=True)
class Quota:
    """The account's limits, whatever session used them."""

    limits: tuple[Limit, ...]


@dataclass(frozen=True)
class Command:
    name: str
    description: str


@dataclass(frozen=True)
class Commands:
    """What the agent runs when a prompt starts with /name."""

    commands: tuple[Command, ...]


@dataclass(frozen=True)
class Reported:
    """Where an agent that keeps no plan says it is, with agents.report_progress."""

    step: int
    total: int
    activity: str
    state: str  # "working", "waiting_user", "waiting_agent" or "blocked"


@dataclass(frozen=True)
class Milestone:
    """What an agent did that says by itself how far it is: a build, a run of the tests, a program, a commit."""

    text: str
    failed: bool = False
    is_commit: bool = False  # the timeline of an agent in a worktree reads those from git


@dataclass(frozen=True)
class Plan:
    """The agent's to-do list: (what, "pending", "in_progress" or "completed")."""

    entries: tuple[tuple[str, str], ...]
