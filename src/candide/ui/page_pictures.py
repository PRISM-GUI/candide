"""The pictures of the Markdown pages shown beside their editors, and of what people wrote on GitHub,
loaded in the background."""

from __future__ import annotations

import concurrent.futures
import logging
import pathlib
import threading
import time
from collections.abc import Callable, Collection

from candide.core import page_pictures
from candide.core.facts import Fact
from candide.core.formula_pictures import FORMULA
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust

_LOGGER = logging.getLogger(__name__)
_PAUSE = 0.7  # after the last key: an address being typed is not asked for letter by letter
_AT_ONCE = 6
_MOST = 200  # of one page
SOURCE = "pictures"  # of the facts about those that do not show
_AGAIN = 60.0  # seconds before a web address that failed is asked for again


class PagePictures:
    def __init__(self, window):
        self.w = window
        self._pages: dict[str, object] = {}  # their documents, by the same key
        self._asked: dict[str, set[str]] = {}  # by page: the addresses loaded, or given up
        self._failed: dict[str, dict[str, float]] = {}  # by page: the web addresses to ask again, and from when
        self._missing: dict[str, dict[str, str]] = {}  # by page: the addresses that show their words, and why
        self._untold: set[str] = set()  # pages with news about those
        self._timers: dict[str, threading.Timer] = {}
        self._loaders = concurrent.futures.ThreadPoolExecutor(_AT_ONCE, thread_name_prefix="candide-pictures")
        self._stopped = False
        window.core.facts.replace_source(SOURCE, {})  # those of the last session

    def stop(self) -> None:
        self._stopped = True
        self.w.core.facts.replace_source(SOURCE, {})
        for timer in self._timers.values():
            timer.cancel()
        self._loaders.shutdown(wait=False, cancel_futures=True)

    def draw_formulas_again(self) -> None:
        """The window became light, or dark."""
        for path, page in self._pages.items():
            for address in self._asked.get(path, ()):
                if address.startswith(FORMULA):
                    self._loaders.submit(self._give, path, page, address)

    def closed(self, path: str) -> None:
        self._pages.pop(path, None)
        self._asked.pop(path, None)
        self._failed.pop(path, None)
        if self._missing.pop(path, None):
            self.w.core.facts.replace(SOURCE, path, [])
        if timer := self._timers.pop(path, None):
            timer.cancel()

    def show(self, path: str, page) -> None:
        """The page of the file `path` was written again: loads what it names that was not asked for yet."""
        self._show(path, page, lambda address: not page_pictures.is_web(address) or self._may_ask())

    def show_said(self, key: str, page, theirs: Collection[str]) -> None:
        """`page` shows what people wrote on GitHub: loads those of `theirs`, the pictures of what they wrote, that GitHub
        hosts. Another host would learn who reads, and a picture an agent names is none of `theirs`: an address can carry
        out what it read."""
        on_github = page_pictures.is_on_github
        self._show(key, page, lambda address: address in theirs and on_github(address) and self._may_ask(), on_github)

    def _may_ask(self) -> bool:
        return self.w.core.settings.current.web_pictures and Trust().trusts(self.w.core.workspace.root)

    def _show(self, path: str, page, wanted: Callable[[str], bool], allowed: Callable[[str], bool] = lambda _: True) -> None:
        """`wanted`: the addresses of the page to load, besides its formulas; `allowed`: the web addresses
        that may be asked, on the way too."""
        if path not in self._asked:
            self._asked[path] = set()
            self._load(path, page, wanted, allowed)
            return
        if path in self._timers:
            self._timers[path].cancel()
        self._timers[path] = threading.Timer(_PAUSE, lambda: self.w._post(lambda: self._load(path, page, wanted, allowed)))
        self._timers[path].daemon = True
        self._timers[path].start()

    def _load(self, path: str, page, wanted: Callable[[str], bool], allowed: Callable[[str], bool]) -> None:
        asked = self._asked.get(path)
        if asked is None or self._stopped:
            return
        failed = self._failed.get(path, {})
        for address in [address for address, when in failed.items() if when <= time.monotonic()]:
            del failed[address]
            asked.discard(address)
        named = page.images()
        self._pages[path] = page
        for address in named[:_MOST]:
            if address not in asked and (address.startswith(FORMULA) or wanted(address)):
                asked.add(address)
                self._loaders.submit(self._give, path, page, address, allowed)
        if path in self._missing:
            self._missing[path] = {address: why for address, why in self._missing[path].items() if address in named}
            self._publish(path)

    def files_changed(self, paths: set[str]) -> None:
        """Pictures of open pages written again, come or gone on the disk."""
        root = self.w.core.workspace.root
        for path, asked in self._asked.items():
            for address in asked:
                if not page_pictures.is_web(address) and not address.startswith(FORMULA) and _named(address, path, root) in paths:
                    self._loaders.submit(self._give, path, self.w.rendered(path), address)

    def _give(self, path: str, page, address: str, allowed: Callable[[str], bool] = lambda _: True) -> None:
        root = self.w.core.workspace.root
        why = ""
        try:
            image = page_pictures.load(address, root / path, root, allowed, self.w.light)
            if not self._stopped:
                page.set_image(address, image.data, image.scale)
        except (OSError, ValueError) as error:  # its words show
            _LOGGER.info("no picture for %s in %s: %s", address, path, error)
            if not address.startswith(FORMULA):  # the words of one read well
                why = str(getattr(error, "strerror", None) or getattr(error, "reason", None) or error)
            if not self._stopped:
                page.set_image(address, None)
        self.w._post(lambda: self._answered(path, address, why))

    def _answered(self, path: str, address: str, why: str) -> None:
        if path not in self._asked or self._stopped:
            return
        if why and page_pictures.is_web(address):
            self._failed.setdefault(path, {})[address] = time.monotonic() + _AGAIN
        missing = self._missing.setdefault(path, {})
        if missing.get(address, "") == why:
            return
        if why:
            missing[address] = why
        else:
            del missing[address]
        if path not in self._untold:  # several come at once: told together
            self._untold.add(path)
            self.w._post(lambda: self._tell(path))

    def _tell(self, path: str) -> None:
        self._untold.discard(path)
        self._publish(path)
        missing = self._missing.get(path, {})
        of_project = path in self.w._documents
        where = f"{path}: " if of_project else ""
        if len(missing) == 1:
            ((address, why),) = missing.items()
            self.w.status.value = f"{where}no picture for {address}: {why}"
        elif missing:
            self.w.status.value = f"{where}{len(missing)} pictures do not show{', see Problems' if of_project else ''}"

    def _publish(self, path: str) -> None:
        """In Problems, at the places of the page's text that name them."""
        if (document := self.w._documents.get(path)) is not None:
            facts = [fact for each in self._missing.get(path, {}).items() for fact in _facts_of(path, document.text, *each)]
            self.w.core.facts.replace(SOURCE, path, facts)


def _facts_of(path: str, text: str, address: str, why: str) -> list[Fact]:
    severity = "information" if page_pictures.is_web(address) else "warning"
    return [
        Fact("diagnostic", Location(path, Range(Position(line, start), Position(line, end))), SOURCE, None,
             f"no picture for {address}: {why}", data={"severity": severity})
        for line, start, end in page_pictures.places_of(address, text) or [(0, 0, 0)]
    ]


def _named(address: str, page: str, root: pathlib.Path) -> str | None:
    try:
        return page_pictures.file_of(address, root / page, root).relative_to(root).as_posix()
    except (OSError, ValueError):
        return None
