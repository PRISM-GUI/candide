"""The pictures of the Markdown pages shown beside their editors, loaded in the background."""

from __future__ import annotations

import concurrent.futures
import logging
import pathlib
import threading
import time

from candide.core import page_pictures
from candide.core.trust import Trust

_LOGGER = logging.getLogger(__name__)
_PAUSE = 0.7  # after the last key: an address being typed is not asked for letter by letter
_AT_ONCE = 6
_MOST = 200  # of one page
_AGAIN = 60.0  # seconds before a web address that failed is asked for again


class PagePictures:
    def __init__(self, window):
        self.w = window
        self._asked: dict[str, set[str]] = {}  # by page: the addresses loaded, or given up
        self._failed: dict[str, dict[str, float]] = {}  # by page: the web addresses to ask again, and from when
        self._timers: dict[str, threading.Timer] = {}
        self._loaders = concurrent.futures.ThreadPoolExecutor(_AT_ONCE, thread_name_prefix="candide-pictures")
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True
        for timer in self._timers.values():
            timer.cancel()
        self._loaders.shutdown(wait=False, cancel_futures=True)

    def closed(self, path: str) -> None:
        self._asked.pop(path, None)
        self._failed.pop(path, None)
        if timer := self._timers.pop(path, None):
            timer.cancel()

    def show(self, path: str, page) -> None:
        """The page of the file `path` was written again: loads what it names that was not asked for yet."""
        if path not in self._asked:
            self._asked[path] = set()
            self._load(path, page)
            return
        if path in self._timers:
            self._timers[path].cancel()
        self._timers[path] = threading.Timer(_PAUSE, lambda: self.w._post(lambda: self._load(path, page)))
        self._timers[path].daemon = True
        self._timers[path].start()

    def _load(self, path: str, page) -> None:
        asked = self._asked.get(path)
        if asked is None or self._stopped:
            return
        failed = self._failed.get(path, {})
        for address in [address for address, when in failed.items() if when <= time.monotonic()]:
            del failed[address]
            asked.discard(address)
        web = self.w.core.settings.current.web_pictures and Trust().trusts(self.w.core.workspace.root)
        for address in page.images()[:_MOST]:
            if address not in asked and (web or not page_pictures.is_web(address)):
                asked.add(address)
                self._loaders.submit(self._give, path, page, address)

    def files_changed(self, paths: set[str]) -> None:
        """Pictures of open pages written again, come or gone on the disk."""
        root = self.w.core.workspace.root
        for path, asked in self._asked.items():
            for address in asked:
                if not page_pictures.is_web(address) and _named(address, path, root) in paths:
                    self._loaders.submit(self._give, path, self.w.rendered(path), address)

    def _give(self, path: str, page, address: str) -> None:
        root = self.w.core.workspace.root
        try:
            image = page_pictures.load(address, root / path, root)
            if not self._stopped:
                page.set_image(address, image.data, image.scale)
        except (OSError, ValueError) as error:  # its words show
            _LOGGER.info("no picture for %s in %s: %s", address, path, error)
            if not self._stopped:
                page.set_image(address, None)
                reason = getattr(error, "strerror", None) or str(error)
                self.w._post(lambda: self._say_failed(path, address, reason))

    def _say_failed(self, path: str, address: str, reason: str) -> None:
        if path not in self._asked:
            return
        if page_pictures.is_web(address):
            self._failed.setdefault(path, {})[address] = time.monotonic() + _AGAIN
        self.w.status.value = f"{path}: no picture for {address}: {reason}"


def _named(address: str, page: str, root: pathlib.Path) -> str | None:
    try:
        return page_pictures.file_of(address, root / page, root).relative_to(root).as_posix()
    except (OSError, ValueError):
        return None
