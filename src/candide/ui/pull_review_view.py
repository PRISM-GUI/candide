"""What the tab of a pull request's file shows: the removed lines and "Comment" above each change,
and the comments, sent or not, under their line. Pure."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass

from candide.plugins.github_model import Draft, LineComment, visible
from candide.plugins.pull_review import PullFile, PullHunk

_WIDTH = 100
Target = PullHunk | Draft | LineComment  # what a click on a row is about


@dataclass(frozen=True)
class Rows:
    phantoms: list[tuple[int, str, list[str], int]]  # PRISM's rows; the tag is an index in `targets`
    targets: list[Target]


def rows_of(file: PullFile, comments: list[LineComment], drafts: list[Draft]) -> Rows:
    """A comment comes right after its line; one on a removed line, after the removed lines."""
    count = file.text.count("\n") + 1
    placed: list[tuple[int, int, Target]] = [(_anchor(hunk), 1, hunk) for hunk in file.hunks]
    for comment in [*comments, *drafts]:
        if comment.line is None:
            continue
        place = (comment.line, 0) if comment.side == "RIGHT" else (_left_anchor(file, comment.line), 2)
        placed.append((*place, comment))
    placed.sort(key=lambda item: item[:2])
    phantoms = [
        (min(block, count), kind, words, tag)
        for tag, (block, _, target) in enumerate(placed)
        for kind, words in _shown(target)
    ]
    return Rows(phantoms, [target for *_, target in placed])


def bars(file: PullFile) -> list[tuple[int, int, str]]:
    return [
        (hunk.new_start - 1, hunk.new_count, "modified" if hunk.old_count else "added")
        for hunk in file.hunks
        if hunk.new_count
    ]


def file_label(file: PullFile, comments: int) -> str:
    added = sum(hunk.new_count for hunk in file.hunks)
    removed = sum(hunk.old_count for hunk in file.hunks)
    about = "not text" if file.text is None else f"+{added} −{removed}"
    if file.kind == "modified" and file.text is not None and not file.hunks:
        about = "its text is the same"  # its permissions changed
    kind = "" if file.kind == "modified" else f", {file.kind}"
    talk = f", {comments} comment{'s' if comments != 1 else ''}" if comments else ""
    return f"{file.path} ({about}{kind}{talk})"


def draft_on_hunk(path: str, hunk: PullHunk) -> Draft:
    """An empty draft on a whole change: its new lines, or the old ones when it only removes."""
    side = "RIGHT" if hunk.new_count else "LEFT"
    first, count = (hunk.new_start, hunk.new_count) if hunk.new_count else (hunk.old_start, hunk.old_count)
    return Draft(path, side, first + count - 1, "", first if count > 1 else None)


def place_text(draft: Draft) -> str:
    lines = f"line {draft.line}" if draft.start is None else f"lines {draft.start} to {draft.line}"
    return f"{draft.path}, {'removed ' if draft.side == 'LEFT' else ''}{lines}"


def _anchor(hunk: PullHunk) -> int:
    return hunk.new_start - 1 if hunk.new_count else hunk.new_start


def _left_anchor(file: PullFile, line: int) -> int:
    holding = (h for h in file.hunks if h.old_start <= line < h.old_start + max(h.old_count, 1))
    hunk = next(holding, None) or min(file.hunks, key=lambda h: abs(h.old_start - line), default=None)
    return _anchor(hunk) if hunk else 0


def _shown(target: Target) -> list[tuple[str, list[str]]]:
    if isinstance(target, PullHunk):
        return [("header", ["Comment"]), *([("removed", list(target.removed))] if target.removed else [])]
    who = "You, not sent" if isinstance(target, Draft) else f"{target.author}, {target.when}"
    wrapped = [row for line in visible(target.body).splitlines() for row in textwrap.wrap(line, _WIDTH)]
    return [("header", [row]) for row in [f"{who}:", *(f"    {row}" for row in wrapped)]]
