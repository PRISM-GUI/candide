import re
import string
from dataclasses import dataclass

from candide.agents.events import (
    Answered,
    ApprovalAsk,
    Led,
    MessageChunk,
    Notice,
    PermissionAsk,
    Prompted,
    Plan,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
    UserMessage,
    approval_key,
    permission_key,
)
from candide.core.page_drawings import with_drawings
from candide.manager.news import FROM_CANDIDE


@dataclass
class Card:
    key: str
    line: str
    actions: tuple[str, ...]


_MARKUP = str.maketrans({c: "\\" + c for c in string.punctuation})


@dataclass
class Thought:
    key: int  # the how manieth of the chat
    text: str


def approval_line(ask: ApprovalAsk) -> str:
    """The short ones first: a long one never hides where a command goes."""
    arguments = dict(sorted(ask.arguments.items(), key=lambda item: len(str(item[1]))))
    return f"{ask.command} {arguments}" if arguments else ask.command


THINKING_LINK = "thinking:"


def _card_markdown(card: Card) -> str:
    """A list item whose text the tool or agent named cannot turn into markup: every ASCII
    punctuation character is escaped, so the diff link after it is the only link."""
    line = card.line.replace("\n", " ").translate(_MARKUP)
    link = f" [Δ diff](<diff:{card.key}>)" if "diff" in card.actions else ""
    return f"- {line}{link}"


_DONE = {"completed": "x", "in_progress": " ", "pending": " "}


def _plan_markdown(plan: Plan) -> str:
    def row(text: str, status: str) -> str:
        line = " ".join(text.split()).translate(_MARKUP)
        return f"- [{_DONE.get(status, ' ')}] " + (f"**{line}**" if status == "in_progress" else line)

    return "\n".join(["**plan:**", "", *(row(text, status) for text, status in plan.entries)])


def _thought_markdown(thought: Thought, is_open: bool) -> str:
    """One line to click, and what was thought under it once open."""
    link = f"[{'▾' if is_open else '▸'} thinking](<{THINKING_LINK}{thought.key}>)"
    if not is_open:
        return link
    return "\n\n".join([link, "\n".join(f"> {line}" for line in thought.text.splitlines())])


def _blocks_markdown(entries: list, open_thoughts: set[int]) -> list[str]:
    """Text entries as they are; cards in a row as one list."""
    blocks: list[str] = []
    for index, entry in enumerate(entries):
        if isinstance(entry, str):
            if entry:
                blocks.append(entry)
        elif isinstance(entry, Thought):
            blocks.append(_thought_markdown(entry, entry.key in open_thoughts))
        elif index > 0 and isinstance(entries[index - 1], Card):
            blocks[-1] += "\n" + _card_markdown(entry)
        else:
            blocks.append(_card_markdown(entry))
    return blocks


_BLOCK = re.compile(r"\s*(```|\[?!\[|~~~|#{1,6}\s|[-*+]\s|\d+[.)]\s|[|><])")


def _answer(text: str) -> str:
    """A block, code or a list, only begins on a line of its own."""
    text = with_drawings(text)
    return f"**agent:**\n\n{text}" if _BLOCK.match(text) else f"**agent:** {text}"


class Transcript:
    """The chat, in order: text blocks (str), what the agent thought (Thought), and tool, question
    and notice lines (Card)."""

    def __init__(self):
        self._entries: list[str | Card | Thought] = []
        self._agent: list[str] = []
        self._thought: list[str] = []
        self._thoughts = 0  # those in _entries
        self._open_thoughts: set[int] = set()
        self._index: dict[str, int] = {}
        self._notices = 0
        self._plan: int | None = None  # its place in _entries, for this turn

    def add(self, event: object) -> None:
        if isinstance(event, MessageChunk):
            self._flush_thought()
            self._agent.append(event.text)
            return
        if isinstance(event, ThoughtChunk):
            self._flush_agent()
            self._thought.append(event.text)
            return
        if isinstance(event, (UserMessage, Prompted)):
            self._add_user(event.text)
            return
        if isinstance(event, Answered):
            self.resolve(event.key, event.text)
            return
        self._flush_agent()
        self._flush_thought()
        if isinstance(event, ToolCall):
            actions = ("diff",) if event.diffs else ()
            line = f"{event.title} — {event.status}"
            self._put(Card(event.id, line, actions))
        elif isinstance(event, Plan):
            self._show_plan(event)
        elif isinstance(event, PermissionAsk):
            self._put(self._permission_card(event))
        elif isinstance(event, ApprovalAsk):
            self._put(Card(approval_key(event.id), approval_line(event), ("Allow", "Deny")))
        elif isinstance(event, TurnEnded):
            if event.stop_reason in ("error", "cancelled"):
                self._entries.append(f"*turn ended: {event.stop_reason}*")
        elif isinstance(event, Led):
            base = f", {event.base}" if event.base else ""
            self._put(Card("led", f"Started by agent {event.by} ({event.title}){base}", ()))
        elif isinstance(event, Notice):
            self._put(Card(self._notice_key(event), event.text, ()))
        elif isinstance(event, SessionEnded):
            self._put(Card("session-ended", event.message, ()))

    def _add_user(self, text: str) -> None:
        self._flush_agent()
        self._flush_thought()
        lines = text.replace("\n", "  \n")  # two spaces: Markdown keeps the line break
        self._entries.append(f"**{'Candide' if text.lstrip('- \n').startswith(FROM_CANDIDE) else 'you'}:** {lines}")
        self._plan = None

    def resolve(self, key: str, text: str) -> None:
        index = self._index.get(key)
        if index is None:
            return
        card = self._entries[index]
        self._entries[index] = Card(card.key, f"{card.line} — {text}", ())

    def markdown(self) -> str:
        blocks = _blocks_markdown(self._entries, self._open_thoughts)
        if self._agent:
            blocks.append(_answer(''.join(self._agent)))
        if self._thought:
            blocks += _blocks_markdown([self._thinking_now()], self._open_thoughts)
        return "\n\n".join(blocks)

    def toggle_thought(self, key: int) -> None:
        """Opens what was thought there, or closes it."""
        self._open_thoughts ^= {key}

    def cards(self) -> list[Card]:
        return [entry for entry in self._entries if isinstance(entry, Card)]

    def _flush_agent(self) -> None:
        if self._agent:
            self._entries.append(_answer(''.join(self._agent)))
            self._agent.clear()

    def _flush_thought(self) -> None:
        if self._thought:
            self._entries.append(self._thinking_now())
            self._thoughts += 1
            self._thought.clear()

    def _thinking_now(self) -> Thought:
        return Thought(self._thoughts, "".join(self._thought))

    def _notice_key(self, notice: Notice) -> str:
        if notice.key:
            return f"notice-{notice.key}"
        self._notices += 1
        return f"notice-{self._notices}"

    def _show_plan(self, plan: Plan) -> None:
        """Where the plan was first told in this turn; its later versions replace it there."""
        text = _plan_markdown(plan) if plan.entries else ""
        if self._plan is None:
            self._plan = len(self._entries)
            self._entries.append(text)
        else:
            self._entries[self._plan] = text

    def _put(self, card: Card) -> None:
        index = self._index.get(card.key)
        if index is None:
            self._index[card.key] = len(self._entries)
            self._entries.append(card)
        else:
            self._entries[index] = card

    def _permission_card(self, event: PermissionAsk) -> Card:
        key = permission_key(event.id)
        if event.auto:
            chosen = event.chosen
            name = next(
                (name for option_id, name, _ in event.options if option_id == chosen),
                chosen,
            )
            label = f"{name} [{chosen}]" if chosen and name != chosen else (chosen or "")
            detail = f"auto: {label}" if label else "auto"
            return Card(key, f"{event.title} ({detail})", ())
        actions = tuple(name for _, name, _ in event.options)
        return Card(key, event.title, actions)
