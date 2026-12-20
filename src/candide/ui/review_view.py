"""What a review tab shows for one file's changes: phantom rows above each change, tinted
line-change bars, the change under the caret and the rows of the changed-files list."""

from candide.agents.review import FileChanges, Hunk

Phantom = tuple[int, str, list[str], int]


def phantoms(changes: FileChanges, block_count: int) -> list[Phantom]:
    return [row for i, hunk in enumerate(changes.hunks)
            for row in _hunk_rows(i, hunk, i in changes.conflicts, block_count)]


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


def list_rows(files: list[FileChanges]) -> list[tuple[str, int]]:
    return [(file.path, _pending(file)) for file in files]


def _hunk_rows(index: int, hunk: Hunk, conflict: bool, block_count: int) -> list[Phantom]:
    block = min(_anchor(hunk), block_count)
    words = ["conflict" if conflict else "Keep", "Drop"]
    removed = [(block, "removed", list(hunk.removed), index)] if hunk.removed else []
    return [(block, "header", words, index), *removed]


def _anchor(hunk: Hunk) -> int:
    return hunk.new_start - 1 if hunk.new_count > 0 else hunk.new_start


def _last_block(hunk: Hunk) -> int:
    return _anchor(hunk) + max(hunk.new_count - 1, 0)


def _pending(file: FileChanges) -> int:
    return 1 if file.kind == "binary" else len(file.hunks)
