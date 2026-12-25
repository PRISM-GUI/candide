"""A diagram's right-click menu: the whole of it saved as a picture, not only what is in view."""

import pathlib
import re
from collections.abc import Callable

import prism

from candide.core.svg_text import steady


def svg_of(diagram, *, light: bool = False) -> bytes:
    return steady(diagram.svg(light=light)).encode()


LOOKS = {
    "Save as SVG…": ("svg", svg_of),
    "Save as SVG, light…": ("svg", lambda diagram: svg_of(diagram, light=True)),
    "Save as PNG…": ("png", lambda diagram: diagram.png(max_side=4000)),
}
_KINDS = {"svg": "SVG picture", "png": "PNG picture"}


def file_name(title: str, ending: str) -> str:
    """A diagram's title as the name of a file: `◇ cache.md #2` gives `cache-md-2.svg`."""
    return (re.sub(r"\W+", "-", title).strip("-") or "diagram") + f".{ending}"


class ExportMenu(prism.Model):
    """The right-click menu of a board: `vb.context_menu(it.menu)`. PRISM's board holds neither the menu
    nor what a choice runs, so keep this as long as the window."""

    menu = prism.context_menu(list(LOOKS))

    def __init__(self, diagram_of: Callable[[], object], title: str, folder: pathlib.Path, say: Callable[[str], None]):
        super().__init__()
        self._diagram_of, self._title, self._folder, self._say = diagram_of, title, folder, say
        self.menu.on_choice(self.chosen)

    def chosen(self, label: str) -> None:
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
            say(_written(pathlib.Path(paths[0]), ending, picture(diagram)))

    prism.choose_files(
        chosen,
        kind="save",
        title="Save the diagram",
        filters=[(_KINDS[ending], ending)],
        start=str(folder / file_name(title, ending)),
    )


def _written(path: pathlib.Path, ending: str, picture: bytes) -> str:
    path = path if path.suffix else path.with_suffix(f".{ending}")
    try:
        path.write_bytes(picture)
    except OSError as error:
        return f"Cannot save the diagram: {error}"
    return f"Saved {path}"
