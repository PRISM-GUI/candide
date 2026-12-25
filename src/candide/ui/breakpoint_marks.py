"""An editor's gutter, the breakpoints and the bookmarks: a click toggles a breakpoint, the marks show both
models, and an edit that moves a mark moves what it stands for (each carries its tag)."""

from candide.core.bookmarks import Bookmarks
from candide.core.breakpoints import Breakpoints
from candide.ui.open_name import OpenName


def show(document, path: str, breakpoints: Breakpoints, bookmarks: Bookmarks) -> None:
    document.set_gutter_marks(breakpoints.gutter(path) + bookmarks.gutter(path))


def attach(document, name: OpenName, breakpoints: Breakpoints, bookmarks: Bookmarks) -> None:
    document.set_gutter_click(lambda block: breakpoints.toggle(name.path, block))

    def follow(marks) -> None:
        breakpoints.follow(name.path, [mark for mark in marks if mark[1] != "bookmark"])
        bookmarks.follow(name.path, [mark for mark in marks if mark[1] == "bookmark"])

    document.observe_gutter_marks(follow)
    lines = document.text.split("\n")
    breakpoints.clamp(name.path, len(lines))
    bookmarks.settle(name.path, lines)
    show(document, name.path, breakpoints, bookmarks)
