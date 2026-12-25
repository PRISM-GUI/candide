"""The Search panel's results: a row per file, the lines found under it."""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Collection

from candide.ui.file_icons import icon_for
from candide.ui.search import Hit, snippet


class HitsTree:
    """A PRISM TreeSource. A row keeps its id while results change, so what is folded stays folded."""

    def __init__(self) -> None:
        self.open: Callable[[Hit], None] = lambda hit: None
        self._hits: dict[str, list[Hit]] = {}
        self._order: list[str] = []
        self._ids: dict[tuple[str, int], int] = {}
        self._keys: list[tuple[str, int]] = []  # id -> (path, the hit's index; -1: the file)

    def show(self, hits: list[Hit]) -> None:
        self._hits = {}
        for hit in hits:
            self._hits.setdefault(hit.path, []).append(hit)
        self._order = list(self._hits)

    def files(self) -> list[int]:
        return [self._id(path, -1) for path in self._order]

    def hits(self) -> list[Hit]:
        return [hit for path in self._order for hit in self._hits[path]]

    def leave_out(self, node: int) -> None:
        """The row goes, a file's with its lines: a replacement will not touch them."""
        path, index = self._keys[node]
        gone = self._hits.get(path, []) if index < 0 else [self._hit(node)]
        self.show([hit for hit in self.hits() if hit not in gone])

    def text(self) -> str:
        return "\n".join(map(_as_place, self.hits()))

    def text_of(self, node: int) -> str:
        path, index = self._keys[node]
        hits = self._hits.get(path, [])
        return "\n".join(map(_as_place, hits if index < 0 else hits[index : index + 1]))

    def _id(self, path: str, index: int) -> int:
        key = (path, index)
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    def _hit(self, node: int) -> Hit | None:
        path, index = self._keys[node]
        hits = self._hits.get(path, [])
        return hits[index] if 0 <= index < len(hits) else None

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._order)

    def root_at(self, index: int) -> int:
        return self._id(self._order[index], -1)

    def child_count(self, node: int) -> int:
        path, index = self._keys[node]
        return len(self._hits.get(path, ())) if index < 0 else 0

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._keys[node][0], index)

    def parent(self, node: int) -> int | None:
        path, index = self._keys[node]
        return None if index < 0 else self._id(path, -1)

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def label(self, node: int) -> str:
        path, index = self._keys[node]
        if index < 0:
            return pathlib.PurePosixPath(path).name
        hit = self._hit(node)
        return "" if hit is None else f"{hit.line + 1}  {snippet(hit)}"

    def note(self, node: int) -> str:
        path, index = self._keys[node]
        if index >= 0:
            return ""
        folder = str(pathlib.PurePosixPath(path).parent)
        found = str(sum(hit.count for hit in self._hits.get(path, ())))
        return found if folder == "." else f"{found}  {folder}"

    def icon(self, node: int) -> str | None:
        path, index = self._keys[node]
        return icon_for(pathlib.PurePosixPath(path).name) if index < 0 else None

    def activate(self, node: int) -> None:
        if (hit := self._hit(node)) is not None:
            self.open(hit)


def _as_place(hit: Hit) -> str:
    """As consoles and other tools read a place in a file."""
    return f"{hit.path}:{hit.line + 1}: {hit.text.strip()}"


def _amount(hits: list[Hit]) -> str:
    files = len({hit.path for hit in hits})
    return f"{sum(hit.count for hit in hits)} in {files} file{'' if files == 1 else 's'}"


def replace_question(hits: list[Hit], opened: Collection[str], old: str, new: str) -> str:
    closed = len({hit.path for hit in hits} - set(opened))
    asked = f"Replace \u201c{old}\u201d with \u201c{new}\u201d, {_amount(hits)}?" if new else f"Remove \u201c{old}\u201d, {_amount(hits)}?"
    if not closed:
        return asked
    return f"{asked} {closed} of the files {'is' if closed == 1 else 'are'} not open and will be written to disk."


def summary(hits: list[Hit], limit: int) -> str:
    if not hits:
        return "Nothing found"
    said = _amount(hits)
    return f"First {said}: ask for something narrower" if len(hits) >= limit else said
