"""Titled lines to click, for a page of things to do."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import NamedTuple

import prism

from candide.ui.late_fields import late_field


class Line(NamedTuple):
    text: str
    note: str
    icon: str
    act: Callable[[], None]
    keys: str = ""


class Section:
    """A title and the lines to click below it; nothing while there is no line. A line's widget serves whatever is there."""

    def __init__(self, window, name: str, title: str):
        self._make = lambda what, field: late_field(window, field, f"start_{name}_{what}")
        self.title = self._make("title", prism.label(title))
        self._there = self._make("there", prism.field(False))
        self._places = self._make("places", prism.list_field([]))
        self._links: list = []
        self.lines: list[Line] = []

    def show(self, lines: Sequence[Line]) -> None:
        self.lines = list(lines)
        for at, line in enumerate(self.lines):
            link = self._link(at)
            link.text, link.note, link.keys = line.text, line.note, line.keys
            link.set_icon(line.icon)
        if len(self._places.to_list()) != len(lines):
            self._places.replace_all([str(at) for at in range(len(lines))])
        self._there.value = bool(lines)

    def _link(self, at: int):
        if at == len(self._links):
            link = self._make(f"line_{at}", prism.command_link(""))
            link.observe(lambda _clicks: self.click(at))
            self._links.append(link)
        return self._links[at]

    def click(self, at: int) -> None:
        if at < len(self.lines):
            self.lines[at].act()

    def build(self, vb) -> None:
        def place() -> None:
            vb.widget(self.title)
            vb.each(self._places, lambda part, at: part.widget(self._links[int(at)]))

        vb.visible_if(self._there, lambda: vb.vstack(place))
