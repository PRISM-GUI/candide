"""The pictures of the Markdown pages shown beside their editors, loaded in the background."""

from __future__ import annotations

import concurrent.futures
import logging
import threading

from candide.core import page_pictures
from candide.core.trust import Trust

_LOGGER = logging.getLogger(__name__)
_PAUSE = 0.7  # after the last key: an address being typed is not asked for letter by letter
_AT_ONCE = 6
_MOST = 200  # of one page


class PagePictures:
    def __init__(self, window):
        self.w = window
        self._asked: dict[str, set[str]] = {}  # by page: the addresses loaded, or given up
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
        web = self.w.core.settings.current.web_pictures and Trust().trusts(self.w.core.workspace.root)
        for address in page.images()[:_MOST]:
            if address not in asked and (web or not page_pictures.is_web(address)):
                asked.add(address)
                self._loaders.submit(self._give, path, page, address)

    def _give(self, path: str, page, address: str) -> None:
        root = self.w.core.workspace.root
        try:
            image = page_pictures.load(address, root / path, root)
            if not self._stopped:
                page.set_image(address, image.data, image.scale)
        except (OSError, ValueError) as error:  # its words stay
            _LOGGER.info("no picture for %s in %s: %s", address, path, error)
