"""The pictures an agent names in its words. A web address can carry out what the agent read, so none is asked for
until the user picks it, by its address, in the right-click menu. A file of the project is only read: it shows."""

from __future__ import annotations

import concurrent.futures
import logging
import pathlib
from collections.abc import Callable

from candide.core import page_pictures
from candide.ui import page_drawings

_LOGGER = logging.getLogger(__name__)
_MOST = 50  # the newest of a chat
_OFFERED = 12
_LONGEST = 110  # of an address in the menu


class ChatPictures:
    """Those of `document`, a chat drawn again and again: `drawn` after each time. All but the reading on the window's thread."""

    def __init__(self, document, menu, post: Callable[[Callable[[], None]], object], say: Callable[[str], None], light: bool = False):
        self._document, self._post, self._say = document, post, say
        self._root: pathlib.Path | None = None  # where the files of the chat shown are; None: they are not known
        self._light = light  # the window
        self._read: set[str] = set()  # the files, formulas and diagrams asked for
        self._loaded: set[str] = set()  # the web addresses the user picked, and that came
        self._offered: dict[str, str] = {}  # the address of each menu item
        self._loaders = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="candide-chat-pictures")
        if menu is not None:  # else the window gives it the clicks on its menu
            menu.on_open(self.menu_items)
            menu.on_choice(self.picked)

    def stop(self) -> None:
        self._loaders.shutdown(wait=False, cancel_futures=True)

    def drawn(self, root: pathlib.Path | None) -> None:
        if root != self._root:
            self._root = root
            self._read.clear()
        for address in self._named():
            if address in self._read:
                continue
            if page_drawings.is_drawn(address):
                self._read.add(address)
                self._loaders.submit(self._show_drawing, address, self._light)
            elif root is not None and not page_pictures.is_web(address):
                self._read.add(address)
                self._loaders.submit(self._show_file, address, root)

    def files_changed(self) -> None:
        """An agent draws the same file again: what is named is read again when the chat is drawn."""
        self._read.clear()

    def set_light(self, light: bool) -> None:
        """The window became light, or dark: its formulas and diagrams are drawn again."""
        if light != self._light:
            self._light = light
            self._read = {address for address in self._read if not page_drawings.is_drawn(address)}
            self.drawn(self._root)

    def menu_items(self) -> list[str]:
        self._offered = {}
        for address in reversed(self._named()):
            asked = page_pictures.asked_as(address)
            if asked is not None and address not in self._loaded and len(self._offered) < _OFFERED:
                self._offered.setdefault(_item(asked), address)
        return [item.replace("&", "&&") for item in self._offered]  # one "&" marks a key of the menu

    def _named(self) -> list[str]:
        return self._document.images()[-_MOST:]

    def picked(self, item: str) -> None:
        if (address := self._offered.get(item)) is not None:
            self._say(f"Loading {page_pictures.asked_as(address)}")
            self._loaders.submit(self._show_web, address)

    def _show_drawing(self, address: str, light: bool) -> None:
        try:
            self._document.set_image(address, *page_drawings.draw(address, light))
        except ValueError as error:  # its words show
            _LOGGER.info("no picture for a formula or a diagram: %s", error)

    def _show_file(self, address: str, root: pathlib.Path) -> None:
        try:
            image = page_pictures.load(page_pictures.in_project(address, root), root / "chat", root)
            if root == self._root:
                self._document.set_image(address, *image)
        except (OSError, ValueError) as error:  # its words show
            _LOGGER.info("no picture for %s: %s", address, error)
            if root == self._root:
                self._document.set_image(address, None)

    def _show_web(self, address: str) -> None:
        try:
            image = page_pictures.load(address, pathlib.Path(), pathlib.Path(), page_pictures.same_place(address))
            self._document.set_image(address, *image)
        except (OSError, ValueError) as error:
            why = str(getattr(error, "strerror", None) or getattr(error, "reason", None) or error)
            self._post(lambda: self._say(f"no picture for {address}: {why}"))
        else:
            self._post(lambda: self._came(address))

    def _came(self, address: str) -> None:
        self._loaded.add(address)
        self._say("")


def _item(address: str) -> str:
    host = page_pictures.host_of(address)
    if len(address) <= _LONGEST:
        return f"Load the picture from {host}: {address}"
    return f"Load the picture from {host}: {address[:70]} … {address[-30:]} ({len(address)} characters)"
