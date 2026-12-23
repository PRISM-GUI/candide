"""What the review of a pull request shows: one file's changes in its new text, what was said on its
lines, and the list of files. Pure."""

from __future__ import annotations

import hashlib
import pathlib
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from candide.core.changed_words import Word, changed_words
from candide.plugins.github_model import Draft, LineComment, visible
from candide.plugins.pull_review import PullFile, PullHunk
from candide.ui.file_icons import FOLDER, icon_for
from candide.ui.git_view import letter_tone

_AROUND = 3  # unchanged lines shown on each side of a change
_FEWEST = 4  # hiding less than that saves nothing
_NOTE = 60
_LETTERS = {"new": "A", "deleted": "D"}
Said = LineComment | Draft
SAID_LINK = "said:"  # then its place in the review


@dataclass(frozen=True)
class Diff:
    """What PRISM's document is given for a file's new text."""

    phantoms: list[tuple[int, str, list[str], int]]  # the removed lines; the tag is their change's index
    removed_words: dict[int, list[Word]]  # by tag
    added_words: list[Word]
    bars: list[tuple[int, int, str]]


def diff_of(file: PullFile) -> Diff:
    lines = (file.text or "").split("\n")
    phantoms, gone, got = [], {}, []
    for index, hunk in enumerate(file.hunks):
        first = _anchor(hunk)
        if hunk.removed:
            phantoms.append((min(first, len(lines)), "removed", list(hunk.removed), index))
        lost, added = changed_words(hunk.removed, lines[first : first + hunk.new_count])
        if lost:
            gone[index] = lost
        got += [(first + line, begin, end) for line, begin, end in added]
    bars = [
        # green whether lines were there before or not: the removed ones stand right above
        (_anchor(hunk), hunk.new_count, "added")
        for hunk in file.hunks
        if hunk.new_count
    ]
    return Diff(phantoms, gone, got, bars)


def folds_of(file: PullFile, said: Iterable[Said]) -> list[tuple[int, int, str]]:
    """The lines hidden at first: those away from a change and from what was said."""
    if not file.text or not file.hunks:
        return []
    count = file.text.count("\n") + 1
    shown = [(_anchor(hunk) - _AROUND, _anchor(hunk) + hunk.new_count + _AROUND) for hunk in file.hunks]
    shown += [(block - 1, block + 2) for block in (block_of(file, one) for one in said) if block is not None]
    folds, at = [], 0
    for first, last in [*sorted(shown), (count, count)]:
        if first - at >= _FEWEST:
            folds.append((at, first - at, f"{first - at} unchanged lines"))
        at = max(at, last)
    return folds


def block_of(file: PullFile, one: Said) -> int | None:
    """Where a comment stands in the new text: its line, or where the line it is about was."""
    if one.line is None:
        return None
    last = (file.text or "").count("\n")
    return min(one.line - 1 if one.side == "RIGHT" else _left_anchor(file, one.line), last)


def notes_of(file: PullFile, said: Iterable[Said]) -> list[tuple[int, str, str]]:
    """What was said, at the end of its line."""
    notes = []
    for one in said:
        if (block := block_of(file, one)) is not None:
            notes.append((block, f"● {who(one)}: {_short(one)}", "warning" if isinstance(one, Draft) else "info"))
    return notes


def who(one: Said) -> str:
    return "you, not sent" if isinstance(one, Draft) else one.author


def talk_text(said: Sequence[Said]) -> str:
    """What was said on a line, as Markdown."""
    return "\n\n---\n\n".join(
        f"**{who(one)}**" + ("" if isinstance(one, Draft) else f", {one.when}") + f"\n\n{visible(one.body)}"
        for one in said
    )


def overview_text(said: Sequence[Said]) -> str:
    """Everything said in the review, each with a link to its line, as Markdown."""
    return "In this review:\n\n" + "\n".join(
        f"- [{pathlib.PurePosixPath(one.path).name}:{one.line}]({SAID_LINK}{index}) {who(one)}: {_as_written(_short(one))}"
        for index, one in enumerate(said)
    )


def _short(one: Said) -> str:
    words = " ".join(visible(one.body).split())
    return words if len(words) <= _NOTE else words[: _NOTE - 1].rstrip() + "…"


def _as_written(text: str) -> str:
    """As it is written: half a comment is no Markdown."""
    return re.sub(r"([\\`*_\[\]<>#|~!&])", r"\\\1", text)


def draft_on_hunk(path: str, hunk: PullHunk) -> Draft:
    """An empty draft on a whole change: its new lines, or the old ones when it only removes."""
    side = "RIGHT" if hunk.new_count else "LEFT"
    first, count = (hunk.new_start, hunk.new_count) if hunk.new_count else (hunk.old_start, hunk.old_count)
    return Draft(path, side, first + count - 1, "", first if count > 1 else None)


def place_text(draft: Draft) -> str:
    lines = f"line {draft.line}" if draft.start is None else f"lines {draft.start} to {draft.line}"
    return f"{pathlib.PurePosixPath(draft.path).name}, {'removed ' if draft.side == 'LEFT' else ''}{lines}"


def digest_of(file: PullFile) -> str:
    """The same for the same changes: a file seen stays seen until they are others."""
    return hashlib.sha256(repr((file.kind, file.text, file.hunks)).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _anchor(hunk: PullHunk) -> int:
    return hunk.new_start - 1 if hunk.new_count else hunk.new_start


def _left_anchor(file: PullFile, line: int) -> int:
    holding = (h for h in file.hunks if h.old_start <= line < h.old_start + max(h.old_count, 1))
    hunk = next(holding, None) or min(file.hunks, key=lambda h: abs(h.old_start - line), default=None)
    return _anchor(hunk) if hunk else 0


class ReviewFiles:
    """The files of a review by folder, each with a box to tick once seen: a PRISM TreeSource."""

    def __init__(self) -> None:
        self.open: Callable[[str], None] = lambda path: None
        self.see: Callable[[str, bool], None] = lambda path, seen: None
        self._files: dict[str, PullFile] = {}
        self._talks: dict[str, int] = {}
        self._seen: set[str] = set()
        self._folders: dict[str, list[str]] = {}  # "" holds the files at the top
        self._ids: dict[str, int] = {}
        self._keys: list[str] = []  # a folder's ends with "/"

    def show(self, files: Sequence[PullFile], talks: dict[str, int], seen: set[str]) -> None:
        self._files = {file.path: file for file in files}
        self._talks, self._seen = talks, seen
        self._folders = {}
        for path in sorted(self._files, key=lambda path: (path.rpartition("/")[0], path)):
            self._folders.setdefault(path.rpartition("/")[0], []).append(path)

    def folders(self) -> list[int]:
        return [self._id(f"{folder}/") for folder in self._folders if folder]

    def order(self) -> list[str]:
        """The files as they stand in the tree."""
        return [key for top in self._tops() for key in ([top] if top in self._files else self._folders[top[:-1]])]

    def node_of(self, path: str) -> int:
        return self._id(path)

    def _tops(self) -> list[str]:
        return [*(f"{folder}/" for folder in self._folders if folder), *self._folders.get("", ())]

    def _id(self, key: str) -> int:
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    def _file(self, node: int) -> PullFile | None:
        return self._files.get(self._keys[node])

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._tops())

    def root_at(self, index: int) -> int:
        return self._id(self._tops()[index])

    def child_count(self, node: int) -> int:
        key = self._keys[node]
        return len(self._folders.get(key[:-1], ())) if key.endswith("/") else 0

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._folders[self._keys[node][:-1]][index])

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def label(self, node: int) -> str:
        key = self._keys[node]
        return key[:-1] if key.endswith("/") else key.rpartition("/")[2]

    def icon(self, node: int) -> str:
        return FOLDER if self._keys[node].endswith("/") else icon_for(self._keys[node].rpartition("/")[2])

    def tone(self, node: int) -> str | None:
        file = self._file(node)
        return letter_tone(_LETTERS.get(file.kind, "")) if file else None

    def note(self, node: int) -> str:
        file = self._file(node)
        return file_note(file, self._talks.get(file.path, 0)) if file else ""

    def checked(self, node: int) -> bool | None:
        file = self._file(node)
        return file.path in self._seen if file else None

    def set_checked(self, node: int, on: bool) -> None:
        if (file := self._file(node)) is not None:
            self.see(file.path, on)

    def activate(self, node: int) -> None:
        if (file := self._file(node)) is not None:
            self.open(file.path)


def file_note(file: PullFile, talks: int) -> str:
    added = sum(hunk.new_count for hunk in file.hunks)
    removed = sum(hunk.old_count for hunk in file.hunks)
    counts = [f"+{added}"] if added else []
    counts += [f"−{removed}"] if removed else []
    about = "not text" if file.text is None else " ".join(counts)
    if file.kind == "modified" and file.text is not None and not file.hunks:
        about = "same text"  # its permissions changed
    return " ".join(part for part in (about, f"● {talks}" if talks else "") if part)
