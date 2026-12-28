"""What a link of a Markdown page may lead to, offered as one writes it: the project's files, and the headings of a page after a #."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from urllib.parse import quote

from candide.ui.file_pages import PICTURES
from candide.ui.page_links import place_of, slugs

OPENS = ("](", "/", "#")
_TYPED = re.compile(r"(!?)\[[^\]]*\]\(<?([^()\s<>]*)$")
_MOST = 500


def offered(page: str, before: str, files: Iterable[str], text_of: Callable[[str], str | None]) -> list[tuple]:
    """For the editor's list, with `before` on the line up to the caret; [] outside a link."""
    if (link := _TYPED.search(before)) is None or "://" in link[2]:
        return []
    typed = link[2]
    address, hash_, _name = typed.partition("#")
    items = _headings(typed, address, page, text_of) if hash_ else _files(page, files, bool(link[1]))
    replaces = (len(typed.encode()), 0)
    return [(label, insert, detail, False, replaces) for label, insert, detail in items]


def _files(page: str, files: Iterable[str], is_picture: bool) -> Iterator[tuple[str, str, str]]:
    """Those nearest to the page first."""
    beside = posixpath.dirname(page)
    named = [posixpath.relpath(file, beside or ".") for file in files if file != page and (not is_picture or file.lower().endswith(PICTURES))]
    for name in sorted(named, key=lambda name: (name.count("../"), name.count("/"), name))[:_MOST]:
        yield name, quote(name), ""


def _headings(typed: str, address: str, page: str, text_of: Callable[[str], str | None]) -> Iterator[tuple[str, str, str]]:
    place = place_of(address, page)
    text = text_of(place.path) if place is not None and place.path.lower().endswith((".md", ".markdown")) else None
    for _line, words, slug in slugs(text or ""):
        name = f"{address}#{slug}"
        yield name, name, words
