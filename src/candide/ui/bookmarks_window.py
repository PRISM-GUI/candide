"""The user's bookmarks, from the Go menu: put one on the caret's line, go from one to the next, or pick one."""

from __future__ import annotations

import functools

from candide.core.location import Location, Position, Range

_NONE = "No bookmark in this project: Go > Bookmark > Toggle Bookmark puts one on the caret's line"


class BookmarksSide:
    """Held by the window, `w`. UI thread."""

    def __init__(self, window):
        self.w = window
        self._bookmarks = window.core.bookmarks
        window._unsubscribers.append(self._bookmarks.observe(lambda path, _lines: window._post(lambda: self._changed(path))))

    def toggle(self) -> None:
        here = self.w._current_line()
        if here is None:
            self.w.status.value = "Open a file first"
        elif self._bookmarks.toggle(*here):
            self.saved(here[0])

    def saved(self, path: str) -> None:
        """What the bookmarks' lines say now is what they are found by later."""
        if self._bookmarks.lines(path):
            self._bookmarks.note(path, self.w._documents[path].text.split("\n"))

    def go(self, step: int) -> None:
        place = self._bookmarks.after(*(self.w._current_line() or ("", -1)), step)
        if place is None:
            self.w.status.value = _NONE
        else:
            self._go_to(*place)

    def choose(self) -> None:
        places = self._bookmarks.all()
        if not places:
            self.w.status.value = _NONE
            return
        self.w._quick.choose([(f"{path}:{line + 1}  {each.text}", functools.partial(self._go_to, path, line)) for path, line, each in places], "Go to a bookmark")

    def _go_to(self, path: str, line: int) -> None:
        start = Position(line, 0)
        self.w._going.jump_to(self.w._here(), Location(path, Range(start, start)), "")

    def _changed(self, path: str) -> None:
        self.w._show_breakpoints(path)
        self.w._menu_bar.refresh()
