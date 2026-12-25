"""A diagram's pictures: for an agent, and saved from its right-click menu, the whole of it, not only what is in view."""

import pathlib
import re
import threading
from collections.abc import Callable

import prism

from candide.core.svg_draw import draw_svg
from candide.core.svg_text import is_measured, steady


def svg_of(diagram, *, light: bool = False) -> bytes:
    return steady(diagram.svg(light=light)).encode()


def png_from_svg(diagram, max_side: int = 4000) -> bytes:
    """Unlike PRISM's own picture, in any script, and a diagram on show stays where the user moved it."""
    return draw_svg(svg_of(diagram), max_side)[0]


def png_of(diagram, max_side: int) -> bytes:
    """Of a diagram no window shows: PRISM's own picture, or one with the computer's fonts when PRISM's lack a letter."""
    own = diagram.png(max_side=max_side)  # first: it lays the cards out, which an SVG does not
    if is_measured(diagram.svg()):
        return own
    try:
        return png_from_svg(diagram, max_side)
    except ValueError:
        return own


LOOKS = {
    "Save as SVG…": ("svg", svg_of),
    "Save as SVG, light…": ("svg", lambda diagram: svg_of(diagram, light=True)),
    "Save as PNG…": ("png", png_from_svg),
}
_KINDS = {"svg": "SVG picture", "png": "PNG picture"}


def file_name(title: str, ending: str) -> str:
    """A diagram's title as the name of a file: `◇ cache.md #2` gives `cache-md-2.svg`."""
    return (re.sub(r"\W+", "-", title).strip("-") or "diagram") + f".{ending}"


class ExportMenu(prism.Model):
    """The right-click menu of a board: `vb.context_menu(it.menu)`. PRISM's board holds neither the menu
    nor what a choice runs, so keep this as long as the window."""

    menu = prism.context_menu(list(LOOKS))

    def __init__(self, diagram_of: Callable[[], object], title: str, folder: pathlib.Path, say: Callable[[str], None], acts: dict[str, Callable[[], None]] | None = None):
        """`acts`: what the menu offers before the pictures."""
        super().__init__()
        self._acts = acts or {}
        if acts:
            self.menu.on_open(lambda: [*acts, "-", *LOOKS])
        self._diagram_of, self._title, self._folder, self._say = diagram_of, title, folder, say
        self.menu.on_choice(self.chosen)

    def chosen(self, label: str) -> None:
        if act := self._acts.get(label):
            act()
        else:
            _save(label, self._diagram_of(), self._title, self._folder, self._say)


def _save(label: str, diagram, title: str, folder: pathlib.Path, say: Callable[[str], None]) -> None:
    ending, picture = LOOKS[label]
    if not diagram.cards():
        say("There is no diagram to save yet")
        return

    def chosen(paths, error) -> None:
        if error:
            say(f"Cannot choose a file: {error}")
        elif paths:
            path = pathlib.Path(paths[0])
            threading.Thread(target=lambda: say(_written(path, ending, lambda: picture(diagram))), name="candide-picture").start()

    prism.choose_files(
        chosen,
        kind="save",
        title="Save the diagram",
        filters=[(_KINDS[ending], ending)],
        start=str(folder / file_name(title, ending)),
    )


def _written(path: pathlib.Path, ending: str, picture: Callable[[], bytes]) -> str:
    path = path if path.suffix else path.with_suffix(f".{ending}")
    try:
        path.write_bytes(picture())
    except (OSError, ValueError) as error:
        return f"Cannot save the diagram: {error}"
    return f"Saved {path}"
