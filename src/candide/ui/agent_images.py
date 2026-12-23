"""The pictures pasted in the agent's prompt. The prompt holds "[Image #1]" where one was pasted:
deleting that text takes the picture out."""

from __future__ import annotations

from collections.abc import Callable

from candide.agents.events import PromptImage


def image_tag(number: int) -> str:
    return f"[Image #{number}]"


class PastedImages:
    """`insert(text)` puts a text at the prompt's caret; `refusal()` says why the agent takes no
    picture, "" when it may."""

    def __init__(self, window, insert: Callable[[str], None], refusal: Callable[[], str]):
        self.w = window
        self._insert, self._refusal = insert, refusal
        self._images: list[PromptImage] = []
        window.ag_prompt.on_paste_image(self._pasted)

    def _pasted(self, mime: str, data: bytes) -> None:
        if refusal := self._refusal():
            self.w.status.value = refusal
            return
        self._images.append(PromptImage(mime, data))
        self._insert(image_tag(len(self._images)) + " ")

    def named(self, prompt: str) -> list[PromptImage]:
        """The pictures whose tag is still in the prompt."""
        return [image for number, image in enumerate(self._images, 1) if image_tag(number) in prompt]

    def take(self) -> list[PromptImage]:
        """Every picture, in the order of the tags, leaving none; `restore` puts them back."""
        taken, self._images = self._images, []
        return taken

    def restore(self, images: list[PromptImage]) -> None:
        self._images = list(images)
