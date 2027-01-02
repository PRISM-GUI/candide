"""The bar of the status bar while something is built or tested, by the user or by an agent: as full as what it prints says, or sliding
when it does not count. What it counts is beside it."""

from __future__ import annotations

from candide.core.build_progress import HowFar, how_far, how_far_tests
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL

_COUNTED = {"build": how_far, TESTS_CHANNEL: how_far_tests}


class ProgressSide:
    """Held by the window, `w`: its pb_* fields."""

    def __init__(self, window):
        self.w = window
        self._runs: dict[int, HowFar | None] = {}  # of the runs not finished, in the order they began; None: not counted
        self._shown = True  # False: the window was asked to show them, and has not yet

    def output_arrived(self, event) -> None:
        """By the thread that reads the output, one event at a time."""
        count = _COUNTED.get(event.channel)
        if count is None:
            return
        before = self._runs
        running = self.w.core.output.running_on(event.channel)
        if event.run in running:
            self._runs = {**before, event.run: count(event.lines) or before.get(event.run)}
        else:  # finished; something may still be said of it
            self._runs = {run: far for run, far in before.items() if run != event.run}
        if self._runs != before:
            self._tell()

    def _tell(self) -> None:
        """Once for all that changes before the window comes to it: a build can count thousands of files a second."""
        if self._shown:
            self._shown = False
            self.w._post(self._show)

    def _show(self) -> None:
        """Of several at once, the last begun."""
        self._shown = True
        runs = list(self._runs.values())
        w, far = self.w, runs[-1] if runs else None
        w.pb_bar.busy = bool(runs) and far is None
        w.pb_bar.value = far.part if far else 0.0
        w.pb_text.value = far.text if far else ""
        w.pb_there.value = bool(runs)

    def build(self, vb) -> None:
        vb.visible_if(self.w.pb_there, lambda: (vb.widget(self.w.pb_bar), vb.widget(self.w.pb_text)))
