"""A build, tests or a program of the user's failed: the panel that shows it offers to ask an agent. The line
stays until the next run; it is in the panel, not above the files, which must not move at each failure."""

from __future__ import annotations

import re

from candide.agents.issue_prompt import failure_task
from candide.core.ansi import strip_ansi
from candide.core.output import OutputEvent
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL
from candide.plugins.run import RUN_CHANNEL

_PANELS = {"build": "build", RUN_CHANNEL: "run", TESTS_CHANNEL: "run"}  # where a channel shows
_TESTS = re.compile(r"(^|[\s/\\])(meson(\.exe)?['\"]? test|ctest(\.exe)?)\b")
_BUILDS = re.compile(r"(^|[\s/\\])(ninja|meson|cmake)(\.exe)?\b")


def what_failed(channel: str, command: str) -> str:
    if channel == TESTS_CHANNEL or _TESTS.search(command):
        return "The tests failed"
    if channel == RUN_CHANNEL:
        return "The program failed"
    return "The build failed" if _BUILDS.search(command) else "The command failed"


class FailureSide:
    """Held by the window, `w`: its fl_* fields, one line for each of the panels build, run and tests."""

    def __init__(self, window, give):
        self.w = window
        self._give = give  # starts an agent on a task; None without agents
        self._channel = {"build": "build", "run": RUN_CHANNEL, "tests": TESTS_CHANNEL}  # whose failure the panel shows
        for panel in self._channel:
            getattr(window, f"fl_{panel}_ask").observe(lambda _clicks, panel=panel: self._ask(panel))
        self._unsubscribe = window.core.output.observe(self._arrived, past=self._arrived) if give is not None else None

    def close(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()

    def line(self, vb, panel: str) -> None:
        w = self.w
        text, ask = getattr(w, f"fl_{panel}_text"), getattr(w, f"fl_{panel}_ask")
        vb.visible_if(getattr(w, f"fl_{panel}"), lambda: vb.hstack(lambda: (vb.widget(text), vb.spacer(), vb.widget(ask))))

    def _arrived(self, event: OutputEvent) -> None:
        if event.kind != "lines" and event.channel in _PANELS:
            self.w._post(lambda: self._show(event.channel))

    def _show(self, channel: str) -> None:
        """As the channel's last run is now: another may have begun since the event."""
        last = self.w.core.output.last(channel)
        if last is None:
            return
        start, _lines, _summary = last
        failed = self.w.core.output.failed(channel) and not start.by_agent  # an agent sees its own failures
        what = what_failed(channel, start.title)
        for panel in {_PANELS[channel], "tests" if what == "The tests failed" else _PANELS[channel]}:
            self._channel[panel] = channel
            getattr(self.w, f"fl_{panel}_text").value = what
            getattr(self.w, f"fl_{panel}").value = failed

    @property
    def can_ask(self) -> bool:
        return self._give is not None

    def ask_about(self, name: str, command: str, output: str) -> None:
        """One failed test alone."""
        if self._give is not None:
            self._give(failure_task(name, command, "It failed.", strip_ansi(output)), "folder", may_continue=True)

    def _ask(self, panel: str) -> None:
        channel = self._channel[panel]
        last = self.w.core.output.last(channel)
        if last is not None and self._give is not None:
            start, lines, summary = last
            what = what_failed(channel, start.title)
            output = "\n".join(map(strip_ansi, lines))
            self._give(failure_task(what, start.title, summary, output), "folder", may_continue=True)
