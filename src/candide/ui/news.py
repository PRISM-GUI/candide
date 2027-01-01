"""What happens where the user is not looking: a dot on the panel that tells it, and a desktop
notification when they are in another program."""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, Mapping

import prism

from candide.agents.events import Answered, ApprovalAsk, PermissionAsk, Prompted, SessionEnded, TurnEnded, approval_key, permission_key
from candide.core.desktop import Desktop
from candide.core.output import OutputEvent

LONG_SECONDS = 10  # what ends sooner is not worth a notification
_PANELS = {"build", "run", "tests"}  # by a run's channel
_WHAT = {"build": "Build", "run": "Program", "tests": "Tests"}


class NewsSide:
    """Held by the window, `w`. `tell` runs on the logic thread."""

    def __init__(self, window, desktop=None, in_front: Callable[[], bool] = prism.in_front):
        self.w = window
        self.desktop = desktop or Desktop()
        self.in_front = in_front
        self._turns: dict[int, float] = {}  # session -> when its turn began
        self._asked: set[tuple[int, str]] = set()  # the sessions' questions the user has not answered
        self._runs: dict[int, tuple[OutputEvent, float]] = {}
        self._unsubscribers = [window.core.output.observe(self._output)]
        if window.core.agents is not None:
            self._unsubscribers.append(window.core.agents.observe(self._agent))

    def close(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self.desktop.close()

    def mark(self, panel: str, says: str = "") -> None:
        """A dot on the panel, unless it is in sight; the pointer resting on its tab reads `says`."""
        self.w.layout.add_news(panel, says=says)

    def _unmark(self, panel: str) -> None:
        """What the dot told is over."""
        if panel in (marked := self.w.layout.news):
            self.w.layout.news = [other for other in marked if other != panel]

    def tell(self, kind: str, panel: str, title: str, text: str, *, waits: bool = False) -> None:
        """A desktop notification, when the user is elsewhere and wants this `kind`; a click shows
        `panel`. `waits`: something waits for the user, so the window calls them too."""
        if self.in_front() or not getattr(self.w.core.settings.current, f"notify_{kind}"):
            return
        name = self.w.core.workspace.root.name
        clicked = functools.partial(self._clicked, panel)
        shown = self.desktop.notify(f"{title} \u2013 {name}", text, clicked, prism.request_attention)
        if waits or not shown:
            prism.request_attention()

    def _clicked(self, panel: str) -> None:
        self.w._post(lambda: self.w._reveal_panel(panel))
        prism.raise_window()

    # Agents

    def _agent(self, session_id: int, event: object) -> None:
        if isinstance(event, (Prompted, ApprovalAsk, PermissionAsk, Answered, TurnEnded, SessionEnded)):
            self.w._post(lambda: self._agent_said(session_id, event, time.monotonic()))

    def _agents_at_work(self, session_id: int, event: object) -> None:
        """The ring of their panel: not while one asks, whose dot would stand behind it."""
        if isinstance(event, ApprovalAsk):
            self._asked.add((session_id, approval_key(event.id)))
        elif isinstance(event, PermissionAsk) and not event.auto:
            self._asked.add((session_id, permission_key(event.id)))
        elif isinstance(event, Answered):
            self._asked.discard((session_id, event.key))
        elif isinstance(event, (TurnEnded, SessionEnded)):
            self._asked = {(asking, key) for asking, key in self._asked if asking != session_id}
        self.w._rings.set("agents", "turns", bool(self._turns) and not self._asked)

    def _agent_said(self, session_id: int, event: object, now: float) -> None:
        self._agent_did(session_id, event, now)
        self._agents_at_work(session_id, event)

    def _agent_did(self, session_id: int, event: object, now: float) -> None:
        if isinstance(event, Answered):
            return
        if isinstance(event, Prompted):
            self._turns[session_id] = now
            return
        if isinstance(event, (ApprovalAsk, PermissionAsk)):
            if isinstance(event, ApprovalAsk) or not event.auto:
                asked = event.command if isinstance(event, ApprovalAsk) else event.title
                asks = f"{self._name(session_id)} asks"
                self.mark("agents", f"{asks}: {asked}")
                self.tell("agents", "agents", asks, asked, waits=True)
            return
        began = self._turns.pop(session_id, now)
        stopped = isinstance(event, TurnEnded) and event.stop_reason == "cancelled"
        if stopped or self._goes_on(session_id):
            return
        well = isinstance(event, TurnEnded) and event.went_well
        title = f"{self._name(session_id)} {'is done' if well else 'stopped'}"
        self.mark("agents", title)
        if not well or now - began >= LONG_SECONDS:
            self.tell("agents", "agents", title, "It waits for your next message" if well else "Its turn failed")

    def _running(self, session_id: int):
        try:
            return self.w.core.agents.get(session_id)
        except KeyError:
            return None

    def _name(self, session_id: int) -> str:
        running = self._running(session_id)
        return running.spec.name if running is not None else "The agent"

    def _goes_on(self, session_id: int) -> bool:
        """With a message that waited for the end of the turn."""
        running = self._running(session_id)
        return running is not None and running.busy

    # Builds, tests and programs

    def _output(self, event: OutputEvent) -> None:
        if event.kind != "lines" and event.channel in _PANELS:
            self.w._post(lambda: self._run_said(event, time.monotonic()))

    def _run_said(self, event: OutputEvent, now: float) -> None:
        self.w._rings.set(event.channel, event.run, event.kind == "start")
        if event.kind == "start":
            self._runs[event.run] = (event, now)
            return
        start, began = self._runs.pop(event.run, (event, now))
        failed = event.tone == "error"
        panel = event.channel
        title, text = f"{_WHAT[event.channel]} {'failed' if failed else 'done'}", event.summary or start.title
        if failed:
            self.mark(panel, f"{title}: {text}")
        else:
            self._unmark(panel)
        if now - began >= LONG_SECONDS and not start.by_agent:  # the end of its turn is what is told
            self.tell("runs", panel, title, text)

    # Problems

    def problems_changed(self, before: Mapping[str, int], after: Mapping[str, int], current: str | None) -> None:
        """The errors by file, of the files that changed. Those of the open file show in its editor."""
        worse = [path for path, count in after.items() if path != current and count > before.get(path, 0)]
        if not self.w.problems_source.has_errors():
            self._unmark("problems")
        if worse:
            self.mark("problems", f"New errors in {worse[0]}" if len(worse) == 1 else f"New errors in {len(worse)} files")
