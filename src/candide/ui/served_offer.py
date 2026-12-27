"""The offer to open in the browser what a program the user runs serves, once it printed its address and that one answers. Logic
thread, but for the threads that knock at the address. Held by the window, `w`. Several runs may print in the Run panel at once: the
offer goes with the one it is about."""

from __future__ import annotations

import socket
import threading
import time
from urllib.parse import urlsplit

from candide.core.images import opened_by
from candide.core.served_pages import address_in, shown
from candide.plugins.pages import opens_the_browser
from candide.plugins.run import RUN_CHANNEL
from candide.ui.offers import Offer
from candide.ui.page_links import open_web

KEY = "served"
TRIES = 10  # of a connection, before the address is taken for one that serves nothing: a client names some too
IMAGE_TRIES = 120  # of an image, which is named before it is started
BETWEEN_SECONDS = 0.5  # a test makes it short
MOST_PLACES = 20  # hosts and ports of one run that are tried: a client may name thousands


class ServedOffer:
    def __init__(self, window):
        self.w = window
        self._running: dict[int, set[str]] = {}  # each run, with the hosts and ports it named
        self._images: dict[int, set[str]] = {}  # the runs of a container image, with the addresses that lead to it
        self._offered: set[int] = set()  # the runs that had their offer: one each
        self._shown: int | None = None  # the run the offer is about

    def output_arrived(self, event) -> None:
        """On the thread that prints: only what matters goes on to the window's."""
        if event.channel != RUN_CHANNEL:
            return
        if event.kind == "start" and (opened := opened_by(event.title)) is not None:
            self._images[event.run] = opened
        if event.kind == "start" and not opens_the_browser(event.title):
            self.w._post(lambda: self._running.setdefault(event.run, set()))
        elif event.kind == "finish":
            self.w._post(lambda: self._ended(event.run))
        elif addresses := self._addresses(event):
            self.w._post(lambda: self._named(event.run, addresses))

    def _addresses(self, event) -> list[str]:
        named, opened = list(filter(None, map(address_in, event.lines))), self._images.get(event.run)
        return named if opened is None else [address for address in named if address in opened]

    def _ended(self, run: int) -> None:
        self._images.pop(run, None)
        self._running.pop(run, None)
        self._offered.discard(run)
        if self._shown == run:
            self._shown = None
            self.w._offers.withdraw(KEY)

    def _named(self, run: int, addresses: list[str]) -> None:
        for address in addresses:
            places = self._running.get(run)
            if places is None or run in self._offered or shown(address) in places or len(places) == MOST_PLACES:
                continue
            places.add(shown(address))
            threading.Thread(target=self._knock, args=(run, address), name="candide-served", daemon=True).start()

    def _knock(self, run: int, address: str) -> None:
        """A thread of its own: until something answers there, for a few seconds. Nothing is sent to it."""
        parts = urlsplit(address)
        for _ in range(IMAGE_TRIES if run in self._images else TRIES):
            if run not in self._running or self.w._closed:
                return
            try:
                socket.create_connection((parts.hostname, parts.port), timeout=1).close()
            except OSError:
                time.sleep(BETWEEN_SECONDS)
            else:
                self.w._post(lambda: self._offer(run, address))
                return

    def _offer(self, run: int, address: str) -> None:
        if run not in self._running or run in self._offered:
            return
        self._offered.add(run)
        self._shown = run
        self.w._offers.make(Offer(KEY, f"Your program answers at {shown(address)}", "Open in the Browser", lambda: _open(address), first=True))


def _open(address: str) -> None:
    """A browser that starts slowly must not hold the window."""
    threading.Thread(target=open_web, args=(address,), name="candide-browser", daemon=True).start()
