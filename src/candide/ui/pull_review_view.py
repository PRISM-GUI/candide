"""What the review of a pull request shows: one file's changes in its new text, what was said on its
lines, and the list of files. Pure."""

from __future__ import annotations

import hashlib
import pathlib
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from candide.core.changed_words import Word, changed_words
from candide.core.page_drawings import with_drawings
from candide.core.page_pictures import PageImage, image_of, size_of
from candide.plugins.change_review import Talk
from candide.plugins.notebook_review import folds_of_cells, reading_of, without_results
from candide.plugins.github_model import Draft, LineComment, visible
from candide.plugins.changed_files import size_text, why_no_text
from candide.plugins.pull_review import PullFile, PullHunk
from candide.ui.file_icons import FOLDER, icon_for
from candide.ui.git_view import letter_tone

_AROUND = 3  # unchanged lines shown on each side of a change
_FEWEST = 4  # hiding less than that saves nothing
_NOTE = 60
_KINDS = {"look": "worth a look", "question": "a question", "problem": "a problem"}
_LETTERS = {"new": "A", "deleted": "D"}
Said = LineComment | Draft | Talk
PICTURE = "version"  # its address in the page of a side
SAID_LINK = "said:"  # then its place in the review
TALK_LINK = "talk:"  # then the conversation's number


@dataclass(frozen=True)
class Diff:
    """What PRISM's document is given for a file's new text."""

    phantoms: list[tuple[int, str, list[str], int]]  # the removed lines; the tag is their change's index
    removed_words: dict[int, list[Word]]  # by tag
    added_words: list[Word]
    bars: list[tuple[int, int, str]]
    file: PullFile  # as it is read: a notebook's lines are those of its cells
    language: str = ""  # of these cells; "" for a file that tells it by its name
    code: tuple[tuple[int, int], ...] | None = None  # the lines of those with code


def diff_of(file: PullFile) -> Diff:
    reading = reading_of(file)
    file = without_results(reading) if reading is not None else file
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
    return Diff(phantoms, gone, got, bars, file, *((reading.language, reading.code) if reading is not None else ()))


def folds_of(file: PullFile, said: Iterable[Said]) -> list[tuple[int, int, str]]:
    """The lines hidden at first: those away from a change and from what was said; of a notebook, what is beside its cells."""
    if (reading := reading_of(file)) is not None:
        changed = without_results(reading)
        return folds_of_cells(reading, far_lines(changed, said) if changed.hunks else [(0, file.text.count("\n") + 1, "")])
    return far_lines(file, said)


def far_lines(file: PullFile, said: Iterable[Said]) -> list[tuple[int, int, str]]:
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
    if one.line is None or (isinstance(one, Talk) and one.older):
        return None
    last = (file.text or "").count("\n")
    if isinstance(one, Talk):
        return min(one.line - 1, last)
    return min(one.line - 1 if one.side == "RIGHT" else _left_anchor(file, one.line), last)


def span_of(file: PullFile, one: Said) -> tuple[int, int] | None:
    """The first and the last line, from 0, of the new text that a comment is about."""
    last = block_of(file, one)
    if last is None:
        return None
    start = one.first if isinstance(one, Talk) else getattr(one, "start", None)
    of_new = isinstance(one, Talk) or one.side == "RIGHT"
    return (min(start - 1, last) if start is not None and of_new else last), last


def notes_of(file: PullFile, said: Iterable[Said]) -> list[tuple[int, str, str]]:
    """What was said, at the end of its line."""
    notes = []
    for one in said:
        if is_open(one) and (block := block_of(file, one)) is not None:
            notes.append((block, f"● {who(one)}: {_short(one)}", _tone(one)))
    return notes


def _tone(one: Said) -> str:
    return "warning" if isinstance(one, Draft) or (isinstance(one, Talk) and one.kind == "problem") else "info"


def is_open(one: Said) -> bool:
    return not isinstance(one, Talk) or one.open


def who(one: Said) -> str:
    if isinstance(one, Talk):
        return one.said[-1][0]
    return "you, not sent" if isinstance(one, Draft) else one.author


def _body(one: Said) -> str:
    return visible(one.said[-1][1] if isinstance(one, Talk) else one.body)


def talk_text(said: Sequence[Said], target: int | None = None) -> str:
    """What was said on a line, as Markdown. Each text is quoted, so none can pass as another's name.
    `target`: the conversation the user would answer, told when there are others."""
    several = sum(isinstance(one, Talk) for one in said) > 1
    return "\n\n---\n\n".join(_words_of(one, target if several else None) for one in said)


def _words_of(one: Said, target: int | None) -> str:
    if not isinstance(one, Talk):
        when = "" if isinstance(one, Draft) else f", {one.when}"
        return f"**{_as_written(who(one))}**{when}\n\n{_quoted(one.body)}"
    about = [_KINDS.get(one.kind, ""), "" if one.open else "resolved", "on an older version" if one.older else ""]
    head = [f"*{', '.join(filter(None, about))}*"] if any(about) else []
    turns = [f"**{name}**\n\n{_quoted(text)}" for name, text in one.said]
    if target is not None and one.id == target:
        turns.append("*Your answer goes here.*")
    elif target is not None:
        turns.append(f"[Answer or resolve this one]({TALK_LINK}{one.id})")
    return "\n\n".join([*head, *turns])


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" for line in with_drawings(visible(text), theirs=True).splitlines())


def overview_text(said: Sequence[Said]) -> str:
    """Everything said in the review, each with a link to its line, as Markdown."""
    return "In this review:\n\n" + "\n".join(
        f"- [{pathlib.PurePosixPath(one.path).name}:{one.line}]({SAID_LINK}{index}) {who(one)}: {_as_written(_short(one))}"
        + (" (on an older version)" if isinstance(one, Talk) and one.older else "")
        for index, one in enumerate(said)
        if is_open(one)
    )


def _short(one: Said) -> str:
    words = " ".join(_body(one).split())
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


def moved_line(old: str, new: str, line: int) -> int:
    """Where a line, from 0, stands in a newer text: as if one block of it had changed."""
    before, after = old.split("\n"), new.split("\n")
    least = min(len(before), len(after))
    head = next((at for at in range(least) if before[at] != after[at]), least)
    tail = next((at for at in range(least - head) if before[-1 - at] != after[-1 - at]), least - head)
    if line < head:
        return line
    if line >= len(before) - tail:
        return line + len(after) - len(before)
    return max(0, min(line, len(after) - tail - 1))


def digest_of(file: PullFile) -> str:
    """The same for the same changes: a file seen stays seen until they are others, also once its text was read."""
    what = (file.kind, None, (), file.version) if file.version else (file.kind, file.text, file.hunks)
    return hashlib.sha256(repr(what).encode("utf-8", "surrogatepass")).hexdigest()[:16]


@dataclass(frozen=True)
class Side:
    """One version of a file that is not text."""

    page: str  # Markdown, which names the picture PICTURE
    picture: PageImage | None = None


def sides_of(file: PullFile, versions: tuple[bytes | None, bytes | None]) -> tuple[Side, Side]:
    sides = zip(("Before", "Now"), (file.kind == "new", file.kind == "deleted"), file.sizes, versions)
    return tuple(_side(name, file.path, absent, size, data) for name, absent, size, data in sides)


def _side(name: str, path: str, absent: bool, size: int | None, data: bytes | None) -> Side:
    if absent or size is None:
        return Side(f"**{name}**\n\n{'Not there' if absent else 'Not a file: another repository, or a folder'}")
    suffix = re.sub(r"[^A-Za-z0-9]", "", pathlib.PurePosixPath(path).suffix)[:12].upper()
    about = f"{suffix} file" if suffix else "File"
    try:
        picture = image_of(data) if data is not None else None
    except ValueError:
        picture = None
    if picture is None:
        return Side(f"**{name}**\n\n{about}, {size_text(size)}")
    width, height = size_of(picture.data)
    pixels = f"{width / picture.scale:.0f} × {height / picture.scale:.0f}"
    return Side(f"**{name}**\n\n{about}, {size_text(size)}, {pixels}\n\n![{name}]({PICTURE})", picture)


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
        self.see: Callable[[list[str], bool], None] = lambda paths, seen: None
        self._files: dict[str, PullFile] = {}
        self._talks: dict[str, int] = {}
        self._seen: set[str] = set()
        self._folders: dict[str, list[str]] = {}  # "" holds the files at the top
        self._tops: list[str] = []
        self._ids: dict[str, int] = {}
        self._keys: list[str] = []  # a folder's ends with "/"

    def show(self, files: Sequence[PullFile], talks: dict[str, int], seen: set[str], order: Sequence[str] = ()) -> None:
        """`order`: the files to read first; their folders come first with them."""
        self._files = {file.path: file for file in files}
        self._talks, self._seen = talks, seen
        self._folders = {}
        rank = {path: index for index, path in enumerate(order)}
        last = len(rank)
        first_of: dict[str, int] = {}
        for path in self._files:
            folder = path.rpartition("/")[0]
            first_of[folder] = min(first_of.get(folder, last), rank.get(path, last))
        for path in sorted(self._files, key=lambda path: (rank.get(path, last), path)):
            self._folders.setdefault(path.rpartition("/")[0], []).append(path)
        self._folders = dict(sorted(self._folders.items(), key=lambda each: (first_of[each[0]], each[0])))
        self._tops = [*(f"{folder}/" for folder in self._folders if folder), *self._folders.get("", ())]

    def folders(self) -> list[int]:
        return [self._id(f"{folder}/") for folder in self._folders if folder]

    def order(self) -> list[str]:
        """The files as they stand in the tree."""
        return [key for top in self._tops for key in ([top] if top in self._files else self._folders[top[:-1]])]

    def node_of(self, path: str) -> int:
        return self._id(path)

    def _id(self, key: str) -> int:
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    def _file(self, node: int) -> PullFile | None:
        return self._files.get(self._keys[node])

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._tops)

    def root_at(self, index: int) -> int:
        return self._id(self._tops[index])

    def child_count(self, node: int) -> int:
        key = self._keys[node]
        return len(self._folders.get(key[:-1], ())) if key.endswith("/") else 0

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._folders[self._keys[node][:-1]][index])

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def parent(self, node: int) -> int | None:
        folder = self._keys[node].rpartition("/")[0]
        return self._id(f"{folder}/") if folder and self._keys[node] in self._files else None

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

    def _under(self, node: int) -> list[str]:
        """The file, or those of the folder."""
        key = self._keys[node]
        return list(self._folders.get(key[:-1], ())) if key.endswith("/") else [key] if key in self._files else []

    def checked(self, node: int) -> bool | None:
        under = self._under(node)
        return self._seen.issuperset(under) if under else None

    def partly_checked(self, node: int) -> bool:
        return not self._seen.isdisjoint(self._under(node))

    def set_checked(self, node: int, on: bool) -> None:
        if under := self._under(node):
            self.see(under, on)

    def activate(self, node: int) -> None:
        if (file := self._file(node)) is not None:
            self.open(file.path)


def file_note(file: PullFile, talks: int) -> str:
    added = sum(hunk.new_count for hunk in file.hunks)
    removed = sum(hunk.old_count for hunk in file.hunks)
    counts = [f"+{added}"] if added else []
    counts += [f"−{removed}"] if removed else []
    about = why_no_text(file) if file.text is None else " ".join(counts)
    if file.kind == "modified" and file.text is not None and not file.hunks:
        about = "same text"  # its permissions changed
    return " ".join(part for part in (about, f"● {talks}" if talks else "") if part)
