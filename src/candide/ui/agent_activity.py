"""What an agent session is doing, for its tab and the line under its chat: working (and on what), asking, done, failed,
ended. Pure: what the session said in, words out."""

from __future__ import annotations

from dataclasses import dataclass

from candide.agents.events import MessageChunk, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded

_RUNNING = ("pending", "in_progress")  # a tool call's status before it ends
_MOST_SAID = 80


@dataclass
class Activity:
    """Told each event of the session; `began` and `took` only for what happens now, not for a conversation read again."""

    working: bool = False
    thinking: bool = False
    tool: str = ""  # the title of the tool call that runs
    ended: bool = False
    last_turn: str = ""  # its stop reason, "" before the first ends
    began: float | None = None  # when the turn began, by time.monotonic()
    took: float | None = None  # how long the last one took

    def apply(self, event: object) -> None:
        if isinstance(event, Prompted):
            self.working, self.thinking, self.tool, self.took = True, False, "", None
        elif isinstance(event, ThoughtChunk):
            self.thinking = True
        elif isinstance(event, MessageChunk):
            self.thinking = False
        elif isinstance(event, ToolCall):
            self.thinking = False
            if event.status in _RUNNING:
                self.tool = event.title or self.tool
            elif event.title in ("", self.tool):  # an update may not say its title again
                self.tool = ""
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self.working, self.thinking, self.tool = False, False, ""
            self.last_turn = event.stop_reason if isinstance(event, TurnEnded) else self.last_turn
            self.ended = isinstance(event, SessionEnded)

    def timed(self, event: object, now: float) -> None:
        """Of an event that happens now."""
        if isinstance(event, Prompted):
            self.began = now
        elif isinstance(event, (TurnEnded, SessionEnded)) and self.began is not None:
            self.took, self.began = now - self.began, None

    @property
    def failed(self) -> bool:
        return self.last_turn == "error"


def tab_mark(activity: Activity, asks: bool, unread: bool) -> str:
    """After the tab's title: what it waits for first, then what it does, then what is new."""
    if asks:
        return " ● asks"
    if activity.working:
        return " ⋯"
    if activity.ended:
        return " · ended"
    if activity.failed:
        return " · failed"
    return " ●" if unread else ""


def tab_tone(activity: Activity, asks: bool, unread: bool) -> str | None:
    """The tone of the dot before the tab's title, in the same order as `tab_mark`; None: no dot."""
    if asks:
        return "warning"
    if activity.working:
        return "info"
    if activity.ended:
        return "muted"
    if activity.failed:
        return "error"
    return "added" if unread else None


def status_line(activity: Activity, asks: bool, now: float) -> str:
    """The line under the chat; "" before the first prompt."""
    if asks:
        return "Waiting for your answer"
    if activity.working:
        doing = f"Running {_short(activity.tool)}" if activity.tool else "Thinking" if activity.thinking else "Working"
        return f"{doing}…" + (f" ({duration(now - activity.began)})" if activity.began is not None else "")
    if activity.ended:
        return "The session ended"
    if not activity.last_turn:
        return ""
    how = {"cancelled": "Stopped", "error": "Failed"}.get(activity.last_turn, "Done")
    return how + (f" in {duration(activity.took)}" if activity.took is not None else "")


def duration(seconds: float) -> str:
    whole = max(0, int(seconds))
    return f"{whole} s" if whole < 60 else f"{whole // 60} min {whole % 60} s"


def _short(title: str) -> str:
    line = title.partition("\n")[0].strip()
    return line if len(line) <= _MOST_SAID else line[: _MOST_SAID - 1] + "…"
