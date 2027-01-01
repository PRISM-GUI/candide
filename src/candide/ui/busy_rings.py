"""The panels where something goes on: a small ring turns on their tab, or on their icon on a side bar."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable
from concurrent.futures import Future

QUICK_SECONDS = 0.3  # what ends sooner shows no ring: it would only blink


class BusyRings:
    """Held by the window. `layout`: its dock's. On the logic thread, `post` brings a call to it."""

    def __init__(self, layout, post: Callable[[Callable[[], None]], object]):
        self._layout, self._post = layout, post
        self._since: dict[tuple[str, Hashable], float] = {}  # by panel and piece of work, when it began
        self._shown: list[str] = []
        self._can_show = hasattr(layout, "busy")  # from prism-gui 0.1.21 on

    def set(self, panel: str, work: Hashable, on: bool) -> None:
        """`work`, any name for it, goes on in `panel`, or no longer does."""
        if not on:
            self._since.pop((panel, work), None)
            self._show()
        elif (panel, work) not in self._since:
            self._since[panel, work] = time.monotonic()
            later = threading.Timer(QUICK_SECONDS + 0.02, lambda: self._post(self._show))
            later.daemon = True
            later.start()

    def follow(self, panel: str, work: Future) -> Future:
        """Until `work` is done."""
        self.set(panel, work, True)
        work.add_done_callback(lambda done: self._post(lambda: self.set(panel, done, False)))
        return work

    def _show(self) -> None:
        now = time.monotonic()
        panels = sorted({panel for (panel, _work), since in self._since.items() if now - since >= QUICK_SECONDS})
        if self._can_show and panels != self._shown:
            self._shown = self._layout.busy = panels
