import re
import string
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.agents.asked import approval_line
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
    WentWith,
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
    command: str = ""  # a shell command the agent runs: a block of its own
    description: str = ""
    status: str = ""
    output: str = ""


ATTACHED = "\U0001f4ce"  # a paper clip, before the name of what went with a prompt
_MARKUP = str.maketrans({c: "\\" + c for c in string.punctuation})


@dataclass
class Thought:
    key: int  # the how manieth of the chat
    text: str


@dataclass
class Said:
    """A prompt: the user's, or one Candide sent for them."""

    who: str
    text: str
    at: str = ""  # the time it went, as 14:02
    attached: tuple[WentWith, ...] = ()


def chat_tones(settings) -> "ChatTones":
    """The tones the user chose, "none" being none."""
    tone = lambda value: "" if value == "none" else value
    return ChatTones(tone(settings.chat_you_tone), tone(settings.chat_candide_tone), tone(settings.chat_thinking_tone))


@dataclass(frozen=True)
class ChatTones:
    """The background of each kind of message, a tone of PRISM's Markdown; "" for none. The agent's words have none."""

    you: str = "info"
    candide: str = "modified"
    thinking: str = "muted"


THINKING_LINK = "thinking:"
OUTPUT_LINK = "output:"
SHORT_OUTPUT = 6  # lines: more are folded until a click opens them


TOOL = "\u2699"  # before what the agent ran, said or asked beside its words


def _card_markdown(card: Card) -> str:
    """A line in italics whose text the tool or agent named cannot turn into markup: every ASCII
    punctuation character is escaped, so the diff link after it is the only link. Not a list: one of the agent that follows would go on it."""
    line = " ".join(card.line.split()).translate(_MARKUP)  # a space at an end would undo the italics
    link = f" [Δ diff](<diff:{card.key}>)" if "diff" in card.actions else ""
    return f"*{TOOL} {line}*{link}"


_DONE = {"completed": "x", "in_progress": " ", "pending": " "}


def _plan_markdown(plan: Plan) -> str:
    def row(text: str, status: str) -> str:
        line = " ".join(text.split()).translate(_MARKUP)
        return f"- [{_DONE.get(status, ' ')}] " + (f"**{line}**" if status == "in_progress" else line)

    return "\n".join(["**plan:**", "", *(row(text, status) for text, status in plan.entries)])


def _thought_markdown(thought: Thought, is_open: bool, tone: str = "") -> str:
    """One line to click, and what was thought under it once open: on its tone, or beside the bar of a quote."""
    link = f"[*{'▾' if is_open else '▸'} Thinking*](<{THINKING_LINK}{thought.key}>)"
    if not is_open:
        return link
    lines = [f"*{line.strip().translate(_MARKUP)}*" if line.strip() else "" for line in thought.text.splitlines()]
    if tone:
        return "\n\n".join([link, _toned(tone, "\n".join(f"{line}  " if line else "" for line in lines))])
    return "\n\n".join([link, "\n".join(f"> {line}" if line else ">" for line in lines)])


def _toned(tone: str, markdown: str) -> str:
    """Blocks on a pale background, one box."""
    return f'<div data-tone="{tone}">\n\n{markdown}\n\n</div>'


def _said_markdown(said: Said, tones: ChatTones) -> str:
    """On the right, in a bubble, its time in its corner (`_bubble`)."""
    return _bubble(said, tones.candide if said.who == "Candide" else tones.you)


def _bubble(said: Said, tone: str) -> str:
    """On the right, as wide as its text, its time in its corner; named only when Candide sent it. Bubbles need
    neither the line between turns nor the name of the user: a change of side parts them."""
    tone = f' data-tone="{tone}"' if tone else ""
    at = f' data-time="{said.at}"' if _is_time(said.at) else ""
    named = f"{_said_by(said.who)}\n\n" if said.who != _YOU else ""
    lines = said.text.replace("\n", "  \n")  # two spaces: Markdown keeps the line break
    said_and_attached = "\n\n".join(part for part in (_tags_kept(lines), attached_markdown(said.attached)) if part)
    return f'<div{tone} data-bubble="right"{at}>\n\n{named}{said_and_attached}\n\n</div>'


def attached_markdown(attached: Iterable[WentWith]) -> str:
    """A line for each, in the words of a file's name, which cannot turn into markup."""
    return "  \n".join(f"{ATTACHED} {' '.join(each.name.split()).translate(_MARKUP)}" for each in attached)


def _is_time(at: str) -> bool:
    hours, colon, minutes = at.partition(":")
    return bool(colon) and len(hours) == len(minutes) == 2 and (hours + minutes).isdecimal()


_FENCE = re.compile(r"\s*(`{3,}(?=[^`]*$)|~{3,})")  # begins a block of code, or ends it
_CODE = re.compile(r"(?<![`\\])(`+)(?!`).+?(?<!`)\1(?!`)")  # in a line, between two runs of as many backticks
_BEFORE_TAG = re.compile(r"(\\*)<")


def _tags_kept(text: str) -> str:
    """A `<` written outside code shows as it is: a `</div>` in a prompt does not end its box, and a block of code left
    open does not go on after it."""
    kept, fence = [], ""
    for line in text.split("\n"):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
        elif mark:
            fence = mark[1]
        else:
            line = _tags_kept_in_line(line)
        kept.append(line)
    return "\n".join([*kept, fence] if fence else kept)


def _tags_kept_in_line(line: str) -> str:
    kept, at = [], 0
    for code in _CODE.finditer(line):
        kept += [_no_tag(line[at:code.start()]), code[0]]
        at = code.end()
    return "".join([*kept, _no_tag(line[at:])])


def _no_tag(text: str) -> str:
    """One written `\\<` is kept already: another backslash would undo it."""
    return _BEFORE_TAG.sub(lambda found: found[0] if len(found[1]) % 2 else f"{found[1]}\\<", text)


def _fenced(text: str, language: str) -> str:
    """A code block that no run of backticks in `text` can end."""
    longest = run = 0
    for letter in text:
        run = run + 1 if letter == "`" else 0
        longest = max(longest, run)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def _shell_markdown(card: Card, is_open: bool) -> list[str]:
    """What it is for over the command, in a block that PRISM colours as a shell's; then what it printed, apart, on a
    muted tone, folded when long."""
    said = " ".join((card.description or "Shell command").split()).translate(_MARKUP)
    status = f" — {card.status.translate(_MARKUP)}" if card.status else ""
    link = f" [Δ diff](<diff:{card.key}>)" if "diff" in card.actions else ""
    blocks = [f"*{TOOL} {said}{status}*{link}", _fenced(card.command, "bash")]
    lines = card.output.rstrip("\n").split("\n") if card.output.strip() else []
    if not lines:
        return blocks
    printed = _output_markdown("\n".join(lines))
    if len(lines) <= SHORT_OUTPUT:
        return [*blocks, "*Output*", printed]
    head = f"[*{'▾' if is_open else '▸'} Output · {len(lines)} lines*](<{OUTPUT_LINK}{card.key}>)"
    return [*blocks, head, *([printed] if is_open else [])]


def _output_markdown(text: str) -> str:
    """On a tone of its own, apart from the command; a PRISM without tones shows it plain."""
    return f'<div data-tone="muted">\n\n{_fenced(text, "console")}\n\n</div>'


def _blocks_markdown(
    entries: list, open_thoughts: set[int], open_outputs: frozenset[str] | set[str] = frozenset(), tones: ChatTones = ChatTones()
) -> list[str]:
    """Text entries as they are; cards in a row as lines of one paragraph, each shell command a block of its own."""
    blocks: list[str] = []
    for index, entry in enumerate(entries):
        if isinstance(entry, str):
            if entry:
                blocks.append(entry)
        elif isinstance(entry, Thought):
            blocks.append(_thought_markdown(entry, entry.key in open_thoughts, tones.thinking))
        elif isinstance(entry, Said):
            blocks.append(_said_markdown(entry, tones))
        elif entry.command:
            blocks += _shell_markdown(entry, entry.key in open_outputs)
        elif index > 0 and isinstance(before := entries[index - 1], Card) and not before.command:
            blocks[-1] += "  \n" + _card_markdown(entry)  # its own line in the same paragraph
        else:
            blocks.append(_card_markdown(entry))
    return blocks


def _said_by(name: str) -> str:
    """Who speaks next, on a line of its own."""
    return f"**{name.translate(_MARKUP)}**"


_YOU = "You"


class Transcript:
    """The chat, in order: text blocks (str), what the agent thought (Thought), and tool, question
    and notice lines (Card). Whoever speaks is named above what they said: a prompt is a bubble on the
    right; `agent`, once a turn, above its first words."""

    def __init__(self, agent: str = "Agent"):
        self.agent = agent
        self._named = False  # the agent was named in this turn
        self._entries: list[str | Card | Thought | Said] = []
        self._agent: list[str] = []
        self._thought: list[str] = []
        self._thoughts = 0  # those in _entries
        self._open_thoughts: set[int] = set()
        self._open_outputs: set[str] = set()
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
            self._add_user(event.text, getattr(event, "at", ""), getattr(event, "attached", ()))
            return
        if isinstance(event, Answered):
            self.resolve(event.key, event.text)
            return
        self._flush_agent()
        self._flush_thought()
        if isinstance(event, ToolCall):
            actions = ("diff",) if event.diffs else ()
            line = f"{event.title} — {event.status}"
            shell = (event.command, event.description, event.status, event.output) if event.command else ()
            self._put(Card(event.id, line, actions, *shell))
        elif isinstance(event, Plan):
            self._show_plan(event)
        elif isinstance(event, PermissionAsk):
            self._put_ask(event)
        elif isinstance(event, ApprovalAsk):
            self._put(Card(approval_key(event.id), approval_line(event.command, event.arguments), ("Allow", "Deny")))
        elif isinstance(event, TurnEnded):
            if event.stop_reason in ("error", "cancelled"):
                self._entries.append(f"*Turn ended: {event.stop_reason}*")
        elif isinstance(event, Led):
            base = f", {event.base}" if event.base else ""
            self._put(Card("led", f"Started by agent {event.by} ({event.title}){base}", ()))
        elif isinstance(event, Notice):
            self._put(Card(self._notice_key(event), event.text, ()))
        elif isinstance(event, SessionEnded):
            self._put(Card("session-ended", event.message, ()))

    def _add_user(self, text: str, at: str = "", attached: tuple[WentWith, ...] = ()) -> None:
        self._flush_agent()
        self._flush_thought()
        who = "Candide" if text.lstrip("- \n").startswith(FROM_CANDIDE) else _YOU
        self._entries.append(Said(who, text, at, attached))
        self._plan, self._named = None, False

    def resolve(self, key: str, text: str) -> None:
        index = self._index.get(key)
        if index is None:
            return
        card = self._entries[index]
        self._entries[index] = replace(card, line=f"{card.line} — {text}", actions=())

    def markdown(self, tones: ChatTones = ChatTones()) -> str:
        blocks = _blocks_markdown(self._entries, self._open_thoughts, self._open_outputs, tones)
        if self._agent:
            blocks.append(self._answer(''.join(self._agent), self._named))
        if self._thought:
            blocks += _blocks_markdown([self._thinking_now()], self._open_thoughts, tones=tones)
        return "\n\n".join(blocks)

    def toggle_thought(self, key: int) -> None:
        """Opens what was thought there, or closes it."""
        self._open_thoughts ^= {key}

    def toggle_output(self, key: str) -> None:
        """Opens what a command printed, or folds it."""
        self._open_outputs ^= {key}

    def cards(self) -> list[Card]:
        return [entry for entry in self._entries if isinstance(entry, Card)]

    def _flush_agent(self) -> None:
        if self._agent:
            self._entries.append(self._answer(''.join(self._agent), self._named))
            self._named = True
            self._agent.clear()

    def _answer(self, text: str, named: bool) -> str:
        text = with_drawings(text)
        return text if named else f"{_said_by(self.agent)}\n\n{text}"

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

    def _put_ask(self, event: PermissionAsk) -> None:
        """A question is about a call that already has its line: it changes that line, and the answer to the
        question finds it too. A call not told yet has a line of its own."""
        card = self._permission_card(event)
        self._put(card)
        self._index[permission_key(event.id)] = self._index[card.key]

    def _permission_card(self, event: PermissionAsk) -> Card:
        key = event.tool or permission_key(event.id)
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
