"""Loads the pictures of results and of texts, beside the window's thread, and gives them to the documents that show them."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from candide.core import page_pictures
from candide.ui import notebook_page, page_drawings
from candide.ui.cell_results import Block

_LOGGER = logging.getLogger(__name__)
_MOST_PICTURES = 200


class BlockPictures:
    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._painter = ThreadPoolExecutor(2, thread_name_prefix="candide-pictures")
        self._stopped = False

    def close(self) -> None:
        self._stopped = True
        self._painter.shutdown(wait=False, cancel_futures=True)

    def show(self, path: str, block: Block, page: notebook_page.Page) -> None:
        """What a block of this file shows now. A picture that takes the place of another one is loaded first: a plot drawn again
        and again does not blink."""
        new = {address: picture for address, picture in page.pictures.items() if address not in block.pictures}

        def turn() -> None:
            if block.content == page.text:
                block.doc.set_text(page.text, markdown=True)
                self._load(path, block, page.pictures)

        if not new or not any(address.startswith(notebook_page.PICTURE) for address in block.pictures):
            turn()
            return
        block.pictures = {**block.pictures, **new}
        self._painter.submit(self._give_all, path, block.doc, new).add_done_callback(lambda _done: self.w._post(turn))

    def draw_again(self, path: str, blocks: Iterable[Block]) -> None:
        """The window became light, or dark."""
        for block in blocks:
            for address in filter(page_drawings.is_drawn, block.pictures):
                self._painter.submit(self.give, path, block.doc, address, None)

    def _load(self, path: str, block: Block, pictures: dict[str, notebook_page.Picture]) -> None:
        inside: Callable[[str], bool] = lambda address: address.startswith(notebook_page.PICTURE) or page_pictures.is_web(address)
        named = {address: None for address in block.doc.images() if not inside(address)}
        wanted = dict([*pictures.items(), *named.items()][:_MOST_PICTURES])
        for address in block.pictures.keys() - wanted.keys():
            block.doc.set_image(address, None)
        new = {address: picture for address, picture in wanted.items() if address not in block.pictures}
        block.pictures = wanted
        for address, picture in new.items():
            self._painter.submit(self.give, path, block.doc, address, picture)

    def _give_all(self, path: str, doc, pictures: dict[str, notebook_page.Picture]) -> None:
        for address, picture in pictures.items():
            self.give(path, doc, address, picture)

    def give(self, path: str, doc, address: str, picture: notebook_page.Picture | None) -> None:
        """On the painter's threads."""
        try:
            if picture is None:
                image = page_drawings.load(address, self._root / path, self._root, light=self.w.light)
            else:
                image = page_pictures.image_of(picture.content())
            if not self._stopped:
                doc.set_image(address, *image)
        except (OSError, ValueError) as error:  # its words show
            _LOGGER.info("no picture for %s in %s: %s", address, path, error)
