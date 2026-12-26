"""A picture pasted in a page of the project: a file beside the page, and what shows it there."""

from __future__ import annotations

import itertools
import pathlib
import re
from collections.abc import Iterator
from urllib.parse import quote, unquote

from candide.core.files import is_own_file
from candide.core.workspace import names_a_project_file

ENDINGS = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}
# As snippets: the first thing one types is what the picture shows.
_SHOWN = {
    ".md": "![${1:picture}](%s)$0",
    ".markdown": "![${1:picture}](%s)$0",
    ".rst": ".. image:: %s\n   :alt: ${1:picture}\n$0",
    ".tex": "\\\\begin{figure\\}\n  \\\\centering\n  \\\\includegraphics[width=\\\\linewidth]{%s\\}\n  \\\\caption{${1:Picture}\\}\n\\\\end{figure\\}\n$0",
}
_NAMED = re.compile(r"!\[[^\]\n]*\]\(<?([^)>\s]+)|^\.\. (?:image|figure):: (\S+)|\\includegraphics\s*(?:\[[^\]\n]*\])?\s*\{([^}\n]+)\}", re.MULTILINE)
_FOLDER = "images"


def takes(page: str) -> bool:
    return pathlib.PurePosixPath(page).suffix.lower() in _SHOWN


def keep(root: pathlib.Path, page: str, text: str, mime: str, data: bytes) -> tuple[str, str]:
    """Writes the picture where those `text` shows already are, else in "images" beside the page. Its path in the project, and the snippet that shows it."""
    if (ending := ENDINGS.get(mime)) is None:
        raise ValueError(f"A picture of the type {mime} cannot be kept")
    beside = pathlib.PurePosixPath(page).parent
    folder = next(_folders_of(root, beside, text), _FOLDER)
    within = str(beside / folder)
    if not is_own_file(root, within):
        raise ValueError(f"{within} is a link, or not the project's")
    (root / within).mkdir(parents=True, exist_ok=True)
    name = _write_new(root / within, pathlib.PurePosixPath(page).stem, ending, data)
    kind = pathlib.PurePosixPath(page).suffix.lower()
    named = str(pathlib.PurePosixPath(folder) / name)
    shown = named.replace("$", "\\$").replace("}", "\\}") if kind == ".tex" else quote(named)  # a % begins a comment there
    return str(beside / folder / name), _SHOWN[kind] % shown


def _folders_of(root: pathlib.Path, beside: pathlib.PurePosixPath, text: str) -> Iterator[str]:
    """Of the pictures of the page that are there, as the page names them."""
    for found in _NAMED.finditer(text):
        named = unquote(next(filter(None, found.groups())))
        if names_a_project_file(named) and is_own_file(root, str(beside / named)) and (root / beside / named).is_file():
            yield str(pathlib.PurePosixPath(named).parent)


def _write_new(folder: pathlib.Path, stem: str, ending: str, data: bytes) -> str:
    for number in itertools.count(1):
        name = f"{stem}-{number}{ending}"
        try:
            with (folder / name).open("xb") as file:
                file.write(data)
        except FileExistsError:
            continue
        return name
    raise AssertionError
