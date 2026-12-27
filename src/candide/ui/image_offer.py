"""The offer to run the image that Run File has just made of a Dockerfile: one line above the files, once for each image made. Refused,
it is not offered again for that file. Held by the window, `w`. Logic thread, but where it is told of an image."""

from __future__ import annotations

from candide.core.images import name_of
from candide.ui.offers import Offer

RUN = "image.run"


class ImageOffer:
    def __init__(self, window):
        self.w = window
        self._told = self.made  # the same object, to be taken out again
        window.core.made_images.append(self._told)

    def close(self) -> None:
        self.w.core.made_images.remove(self._told)

    def made(self, path: str) -> None:
        """On the thread that made the image: the offer is made on the window's own."""
        self.w._post(lambda: self._offer(path))

    def _offer(self, path: str) -> None:
        name = name_of(path, self.w.core.workspace.root.resolve().name)
        self.w._offers.make(Offer(f"{RUN}:{path}", f"The image {name} is made: run it?", "Run It", lambda: self._run(path), first=True))

    def _run(self, path: str) -> None:
        self.w._run_command(RUN, worker=self.w.core.builder, path=path)
