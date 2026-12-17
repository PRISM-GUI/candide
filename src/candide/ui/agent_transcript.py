from dataclasses import dataclass

from candide.agents.events import (
    MessageChunk,
    Notice,
    PermissionAsk,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
)


@dataclass
class Card:
    key: str
    line: str
    actions: tuple[str, ...]


class Transcript:
    def __init__(self):
        self._blocks: list[str] = []
        self._agent: list[str] = []
        self._thought: list[str] = []
        self._cards: list[Card] = []
        self._index: dict[str, int] = {}
        self._notices = 0

    def add(self, event: object) -> None:
        if isinstance(event, MessageChunk):
            self._flush_thought()
            self._agent.append(event.text)
            return
        if isinstance(event, ThoughtChunk):
            self._flush_agent()
            self._thought.append(event.text)
            return
        self._flush_agent()
        self._flush_thought()
        if isinstance(event, ToolCall):
            actions = ("diff",) if event.diffs else ()
            line = f"{event.title} — {event.status}"
            self._put(Card(event.id, line, actions))
        elif isinstance(event, PermissionAsk):
            self._put(self._permission_card(event))
        elif isinstance(event, TurnEnded):
            if event.stop_reason in ("error", "cancelled"):
                self._blocks.append(f"*turn ended: {event.stop_reason}*")
        elif isinstance(event, Notice):
            self._put(Card(self._notice_key(event), event.text, ()))
        elif isinstance(event, SessionEnded):
            self._put(Card("session-ended", event.message, ()))

    def add_user(self, text: str) -> None:
        self._flush_agent()
        self._flush_thought()
        self._blocks.append(f"**you:** {text}")

    def add_approval(self, key: str, command: str, arguments: dict) -> Card:
        line = f"{command} {arguments}" if arguments else command
        card = Card(key, line, ("Allow", "Deny"))
        self._put(card)
        return card

    def resolve(self, key: str, text: str) -> None:
        index = self._index.get(key)
        if index is None:
            return
        card = self._cards[index]
        self._cards[index] = Card(card.key, f"{card.line} — {text}", ())

    def markdown(self) -> str:
        blocks = list(self._blocks)
        if self._agent:
            blocks.append(f"**agent:** {''.join(self._agent)}")
        if self._thought:
            quote = "\n".join(
                f"> {line}" for line in "".join(self._thought).splitlines()
            )
            blocks.append(
                "<details><summary>thinking</summary>\n\n"
                f"{quote}\n\n</details>"
            )
        return "\n\n".join(blocks)

    def cards(self) -> list[Card]:
        return list(self._cards)

    def _flush_agent(self) -> None:
        if self._agent:
            self._blocks.append(f"**agent:** {''.join(self._agent)}")
            self._agent.clear()

    def _flush_thought(self) -> None:
        if self._thought:
            text = "".join(self._thought)
            quote = "\n".join(f"> {line}" for line in text.splitlines())
            self._blocks.append(
                "<details><summary>thinking</summary>\n\n"
                f"{quote}\n\n</details>"
            )
            self._thought.clear()

    def _notice_key(self, notice: Notice) -> str:
        if notice.key:
            return f"notice-{notice.key}"
        self._notices += 1
        return f"notice-{self._notices}"

    def _put(self, card: Card) -> None:
        index = self._index.get(card.key)
        if index is None:
            self._index[card.key] = len(self._cards)
            self._cards.append(card)
        else:
            self._cards[index] = card

    def _permission_card(self, event: PermissionAsk) -> Card:
        key = f"permission-{event.id}"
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
