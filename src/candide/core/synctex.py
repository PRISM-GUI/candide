"""Where a line of a LaTeX paper is in its PDF, and back, as the engine writes it in NAME.synctex.gz
(https://github.com/jlaurens/synctex, "synctex_parser_readme.txt" and man 5 synctex)."""

from __future__ import annotations

import gzip
import os
import pathlib
import re
from collections import Counter
from collections.abc import Iterator
from typing import NamedTuple

from candide.core.files import read_regular

_POINTS = 72 / 72.27 / 65536  # a PDF's points in one of TeX's smallest units
_NEAR = 0.1  # points
_MOST_BYTES = 64 << 20  # of the file as it is on the disk
_MOST_TEXT = 512 << 20
_RECORD = re.compile(rb"^([\[(hvxkg$])(\d+),(\d+)(?:,-?\d+)?:(-?\d+),(-?\d+|=)(?::(-?\d+),(-?\d+),(-?\d+))?")


class Place(NamedTuple):
    """A line of text on a page: points, from the page's left top."""

    page: int  # from 0
    x: float
    y: float
    width: float
    height: float


class _Mark(NamedTuple):
    page: int
    x: float
    y: float
    tag: int
    line: int  # from 1
    box: Place  # the line of text around it
    is_within: bool  # not the box itself, nor what fills it to its end


class SyncError(ValueError):
    pass


class Sync:
    def __init__(self, files: dict[int, str], marks: list[_Mark]):
        self._files, self._marks = files, marks

    def places(self, file: str, line: int) -> list[Place]:
        """Of the line, from 0, of a file by its full name; of the next one that shows something when it does not."""
        tags = {tag for tag, name in self._files.items() if name == file}
        ours = [mark for mark in self._marks if mark.tag in tags]
        near = min((mark.line for mark in ours if mark.line > line), default=None) or max((mark.line for mark in ours), default=None)
        there = [mark for mark in ours if mark.line == near]
        # A paragraph's last box is said to be of the line after it, as is what fills it up.
        found = Counter(mark.box for mark in [mark for mark in there if mark.is_within] or there)
        if not found:
            return []
        # The head and the foot of a page are said to be of the line that was read when it was full: they hold little of it.
        (best, most), = found.most_common(1)
        return [box for box, count in found.items() if box.page == best.page and count * 4 >= most]

    def line_at(self, page: int, x: float, y: float) -> tuple[str, int] | None:
        """The file and the line, from 0, of what is there."""
        here = [mark for mark in self._marks if mark.page == page]
        if not here:
            return None
        best = min(here, key=lambda mark: (_outside(mark.box, x, y), mark.box.width * mark.box.height, abs(mark.x - x)))
        return self._files[best.tag], best.line - 1


def _outside(box: Place, x: float, y: float) -> float:
    return max(box.x - x, x - box.x - box.width, 0) + 4 * max(box.y - y, y - box.y - box.height, 0)  # the line beside is further


def read(pdf: pathlib.Path) -> Sync:
    """The one beside a PDF."""
    for suffix in (".synctex.gz", ".synctex"):
        path = pdf.with_suffix(suffix)
        if path.is_file():
            data = read_regular(path, _MOST_BYTES, allow_symlink=False)
            return parsed(_unpacked(data) if suffix.endswith("gz") else data, pdf.parent)
    raise SyncError("the PDF was made without what tells its lines (SyncTeX)")


def _unpacked(data: bytes) -> bytes:
    import io

    try:
        with gzip.open(io.BytesIO(data)) as file:
            text = file.read(_MOST_TEXT + 1)
    except (OSError, EOFError) as error:
        raise SyncError("what tells the PDF's lines is cut: make it again") from error
    if len(text) > _MOST_TEXT:
        raise SyncError("the paper is too long")
    return text


def parsed(text: bytes, folder: pathlib.Path) -> Sync:
    head, _, content = text.partition(b"\nContent:")
    files = {int(tag): _full(name, folder) for tag, name in re.findall(rb"^Input:(\d+):(.*)$", text, re.MULTILINE)}
    said = {name: int(value) for name, value in re.findall(rb"^(Magnification|Unit|X Offset|Y Offset):(-?\d+)", head, re.MULTILINE)}
    unit = said.get(b"Unit", 1) * said.get(b"Magnification", 1000) / 1000 * _POINTS
    dx, dy = (said.get(name, 0) * _POINTS for name in (b"X Offset", b"Y Offset"))
    return Sync(files, [mark for mark in _marks(content, unit, dx, dy) if mark.tag in files])


def _full(name: bytes, folder: pathlib.Path) -> str:
    return os.path.normpath(folder / os.fsdecode(name))  # as written: a file from elsewhere may name one of the network


def _marks(content: bytes, unit: float, dx: float, dy: float) -> Iterator[_Mark]:
    page, last_y, boxes = 0, 0, []
    for row in content.splitlines():
        kind = row[:1]
        if kind == b"{":
            page, boxes = int(row[1:] or b"1") - 1, []
        elif kind in b")]" and boxes and row:
            boxes.pop()
        elif found := _RECORD.match(row):
            y = last_y = last_y if found[5] == b"=" else int(found[5])
            x, tag, line = int(found[4]), int(found[2]), int(found[3])
            if found[6] is not None and kind in b"([":
                width, height, depth = (int(found[at]) * unit for at in (6, 7, 8))
                boxes.append(Place(page, x * unit + dx, y * unit + dy - height, width, height + depth) if kind == b"(" else None)
            if (box := next((each for each in reversed(boxes) if each is not None), None)) is not None:
                at = x * unit + dx
                yield _Mark(page, at, y * unit + dy, tag, line, box, kind != b"(" and at < box.x + box.width - _NEAR)
        elif row.startswith((b"[", b"(")):
            boxes.append(None)  # so that its end is its own
