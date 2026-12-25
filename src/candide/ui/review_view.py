"""What a review tab shows for one file's changes: phantom rows above each change, tinted
line-change bars, the change under the caret and the rows of the changed-files list."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from candide.agents.review import FileChanges, Hunk
from candide.plugins.changed_files import PullFile, PullHunk
from candide.plugins.notebook_review import folds_of_cells, reading_of
from candide.ui.pull_review_view import far_lines

Phantom = tuple[int, str, list[str], int]


@dataclass(frozen=True)
class Shown:
    """A file as its tab shows it: as it is, or a notebook by its cells, which is not typed in."""

    text: str
    changes: FileChanges  # as many as there are, in the same order
    folds: list[tuple[int, int, str]] = field(default_factory=list)
    names: Mapping[int, str] = field(default_factory=dict)  # of the changes that show nothing
    language: str = ""  # of its cells; "" for a file that tells it by its name
    code: tuple[tuple[int, int], ...] | None = None  # the lines of a notebook's cells with code

    def together(self, index: int) -> tuple[int, ...]:
        """The changes decided with this one: a cell that ran again has another number, and other results."""
        hunks = self.changes.hunks
        if index not in self.names:
            return (index,)
        return tuple(i for i, name in self.names.items() if (name, _anchor(hunks[i])) == (self.names[index], _anchor(hunks[index])))

    def decisions(self) -> list[tuple[int, ...]]:
        return list(dict.fromkeys(self.together(index) for index in range(len(self.changes.hunks))))


def shown(changes: FileChanges, text: str) -> Shown:
    hunks = tuple(PullHunk(h.old_start, h.old_count, h.new_start, h.new_count, h.removed) for h in changes.hunks)
    reading = reading_of(PullFile(changes.path, changes.kind, text, hunks)) if _are_of(changes, text) else None
    if reading is None:
        return Shown(text, changes)
    placed = tuple(
        replace(hunk, new_start=there.new_start, new_count=there.new_count, removed=there.removed)
        for hunk, there in zip(changes.hunks, reading.file.hunks, strict=True)
    )
    folds = folds_of_cells(reading, far_lines(reading.file, []))
    names = {index: f"results of {whose}" for index, whose in reading.only.items()}
    return Shown(reading.file.text, replace(changes, hunks=placed), folds, names, reading.language, reading.code)


def _are_of(changes: FileChanges, text: str) -> bool:
    """Whether the changes are where they say: the text was read after them."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    return all(tuple(lines[_anchor(hunk) :][: hunk.new_count]) == hunk.added for hunk in changes.hunks)


def phantoms(view: Shown) -> list[Phantom]:
    changes, count = view.changes, view.text.count("\n") + 1
    return [row for first, *others in view.decisions()
            for row in _hunk_rows(first, changes.hunks[first], not changes.conflicts.isdisjoint((first, *others)), count, view.names.get(first))]


def line_changes(changes: FileChanges) -> list[tuple[int, int, str]]:
    return [(hunk.new_start - 1, hunk.new_count, "added" if hunk.old_count == 0 else "modified")
            for hunk in changes.hunks if hunk.new_count > 0]


def hunk_at(changes: FileChanges, block: int) -> int | None:
    """The change covering the caret block, else the next one below it."""
    return next((i for i, hunk in enumerate(changes.hunks) if _last_block(hunk) >= block), None)


def change_block(changes: FileChanges, block: int, block_count: int, forward: bool) -> int | None:
    """Where the next change below the caret block starts (`forward`), else the previous one
    above it; None when there is none."""
    starts = sorted({min(_anchor(hunk), block_count - 1) for hunk in changes.hunks})
    if forward:
        return next((start for start in starts if start > block), None)
    return next((start for start in reversed(starts) if start < block), None)


def _hunk_rows(index: int, hunk: Hunk, conflict: bool, block_count: int, name: str | None) -> list[Phantom]:
    block = min(_anchor(hunk), block_count)
    words = [*([name] if name else []), "conflict" if conflict else "Keep", "Drop"]
    removed = [(block, "removed", list(hunk.removed), index)] if hunk.removed else []
    return [(block, "header", words, index), *removed]


def _anchor(hunk: Hunk) -> int:
    return hunk.new_start - 1 if hunk.new_count > 0 else hunk.new_start


def _last_block(hunk: Hunk) -> int:
    return _anchor(hunk) + max(hunk.new_count - 1, 0)
