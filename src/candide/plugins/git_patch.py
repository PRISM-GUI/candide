"""Part of a file's diff as a patch of its own: what `git apply` takes to stage, unstage or discard one change, or some
of its lines. Pure, and in bytes: a file may be in any encoding, and end its lines as it likes."""

from __future__ import annotations

import dataclasses
import itertools
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass

KEPT, REMOVED, ADDED = b" ", b"-", b"+"
_HUNK = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_SAFE_NAME = re.compile(rb"[A-Za-z0-9._/@%+=:,-]+")
_SUBMODULE = b"160000"
_CONTEXT = 3  # lines around a change, for git to find it


@dataclass(frozen=True)
class PatchLine:
    sign: bytes  # KEPT, REMOVED or ADDED
    text: bytes
    at: int = -1  # its line in the diff, from 0
    ended: bool = True  # False: the file's last line, with no newline after it


@dataclass(frozen=True)
class PatchHunk:
    at: int  # the line in the diff of its "@@"
    old_start: int
    new_start: int
    lines: tuple[PatchLine, ...]

    @property
    def end(self) -> int:
        """The line in the diff after its last one."""
        return max((line.at for line in self.lines), default=self.at) + 1


@dataclass(frozen=True)
class FileDiff:
    hunks: tuple[PatchHunk, ...]
    created: bytes | None = None  # the mode of a file that was not there before
    deleted: bytes | None = None  # and of one that is not there after


def shown(raw: bytes) -> str:
    """The diff as text, a line of it for each of `raw`'s: a line's place is the same in both."""
    return "\n".join(_text(line) for line in raw.split(b"\n"))


def folds(raw: bytes) -> list[tuple[int, int, str]]:
    """What the document hides away, as `set_folds` takes it: git's own lines, which say nothing of the file,
    above the first change; and each change's head folded to its own words, so that it reads as a muted line
    and not as one removed. The lines behind them keep their places, so a line chosen in the diff is still the
    one a patch takes. Folds that meet are one: the first change's head has git's lines in its own."""
    lines = raw.split(b"\n")
    heads = [at for at, line in enumerate(lines) if _HUNK.match(line)]
    if not heads:  # no line to choose from: binary, a submodule, a mode alone
        return []
    first, *others = heads
    return [(0, first + 1, _text(lines[first])), *((at, 1, _text(lines[at])) for at in others)]


def _text(line: bytes) -> str:
    return line.removesuffix(b"\r").decode("utf-8", "replace").replace("\r", "\N{SYMBOL FOR CARRIAGE RETURN}")


def parse(raw: bytes) -> FileDiff | None:
    """The diff of one file; None when there is no line to choose in it: a binary file, a submodule, a mode alone."""
    lines = raw.split(b"\n")
    first = next((at for at, line in enumerate(lines) if _HUNK.match(line)), None)
    if first is None:
        return None
    head = lines[:first]
    if any(line.split(b" ")[-1] == _SUBMODULE for line in head):
        return None
    return FileDiff(tuple(_hunks(lines, first)), _mode(head, b"new file mode "), _mode(head, b"deleted file mode "))


def hunk_at(diff: FileDiff, line: int) -> PatchHunk | None:
    """The hunk that has the diff's `line`; the first one for a line above them all."""
    if not diff.hunks:
        return None
    return next((hunk for hunk in reversed(diff.hunks) if hunk.at <= line), diff.hunks[0])


def changed_lines(hunks: Iterable[PatchHunk], within: range | None = None) -> set[int]:
    """The diff's lines that add or remove something."""
    return {
        line.at for hunk in hunks for line in hunk.lines if line.sign != KEPT and (within is None or line.at in within)
    }


def lines_of(diff: FileDiff, first: int, last: int) -> set[int]:
    """The diff's lines that make the changes of the file's lines `first` to `last`, from 1, as the file is after it: with
    the lines they replace, and those removed just before, between or after them."""
    chosen: set[int] = set()
    for hunk in diff.hunks:
        number = hunk.new_start + (1 if all(line.sign == REMOVED for line in hunk.lines) else 0)
        for kept, run in _runs(hunk.lines):
            if not kept:
                chosen |= _changes_in(run, number, range(first, last + 1))
            number += sum(line.sign != REMOVED for line in run)
    return chosen


def _changes_in(run: list[PatchLine], number: int, wanted: range) -> set[int]:
    """`number`: the file's line that the run's first added line is, or the one after what it removes."""
    removed = [line.at for line in run if line.sign == REMOVED]
    added = [line.at for line in run if line.sign == ADDED]
    if not added:
        return set(removed) if number in wanted or number - 1 in wanted else set()
    taken = [i for i in range(len(added)) if number + i in wanted]
    replaced = [removed[i] for i in taken] if len(removed) == len(added) else removed if taken else []
    return {added[i] for i in taken} | set(replaced)


def partial(diff: FileDiff, path: bytes, chosen: Collection[int], undo: bool = False) -> bytes | None:
    """The patch of the lines `chosen` (their places in the diff) alone, for `git apply`; `undo`: the one that takes them
    back from the file as it is after the diff. `path` is from the repository's top. None when no line is chosen."""
    if undo:
        diff = _turned(diff)
    hunks = [cut for hunk in diff.hunks if (cut := _cut(hunk, chosen)) is not None]
    if not hunks:
        return None
    all_gone = diff.deleted is not None and not any(line.sign != REMOVED for hunk in hunks for line in hunk.lines)
    return b"".join([*_head(path, diff.created, diff.deleted if all_gone else None), *_body(hunks)])


def after(before: bytes, diff: FileDiff) -> bytes:
    """The file once `diff` is applied to what it was."""
    lines = _file_lines(before)
    for hunk in reversed(diff.hunks):
        first = hunk.old_start - 1 if any(line.sign != ADDED for line in hunk.lines) else hunk.old_start
        lines[first : first + sum(line.sign != ADDED for line in hunk.lines)] = [line for line in hunk.lines if line.sign != REMOVED]
    return b"".join(line.text + (b"\n" if line.ended else b"") for line in lines)


def between(path: bytes, before: bytes, now: bytes) -> bytes | None:
    """The patch from one text of a file to another, in one hunk; None when they are the same."""
    old, new = _file_lines(before), _file_lines(now)
    ahead = _alike(old, new)
    behind = _alike(old[ahead:][::-1], new[ahead:][::-1])
    if ahead == len(old) == len(new):
        return None
    first, last = max(ahead - _CONTEXT, 0), len(old) - behind
    lines = [
        *old[first:ahead],
        *(dataclasses.replace(line, sign=REMOVED) for line in old[ahead:last]),
        *(dataclasses.replace(line, sign=ADDED) for line in new[ahead : len(new) - behind]),
        *old[last : last + _CONTEXT],
    ]
    return b"".join([*_head(path, None, None), *_body([PatchHunk(0, first + 1, first + 1, tuple(lines))])])


def _file_lines(data: bytes) -> list[PatchLine]:
    *lines, last = data.split(b"\n")
    return [*(PatchLine(KEPT, line) for line in lines), *([PatchLine(KEPT, last, ended=False)] if last else [])]


def _alike(some: list[PatchLine], others: list[PatchLine]) -> int:
    """How many are the same at the beginning."""
    pairs = zip(some, others)
    return next((at for at, (one, other) in enumerate(pairs) if (one.text, one.ended) != (other.text, other.ended)), min(len(some), len(others)))


def _hunks(lines: list[bytes], at: int) -> Iterator[PatchHunk]:
    while at < len(lines) and (match := _HUNK.match(lines[at])) is not None:
        old_start, old_count, new_start, new_count = (int(number or 1) for number in match.groups())
        body = _body_lines(lines, at + 1, old_count, new_count)
        yield PatchHunk(at, old_start, new_start, tuple(body))
        at += 1 + len(body) + sum(not line.ended for line in body)


def _body_lines(lines: list[bytes], at: int, old: int, new: int) -> list[PatchLine]:
    """As many as the hunk's head counts: a removed line may itself look like a head."""
    body: list[PatchLine] = []
    while at < len(lines) and (old > 0 or new > 0 or lines[at].startswith(b"\\")):
        line = lines[at]
        if line.startswith(b"\\"):  # "\ No newline at end of file"
            body[-1] = dataclasses.replace(body[-1], ended=False)
        else:
            sign = line[:1] or KEPT
            body.append(PatchLine(sign, line[1:], at))
            old -= sign != ADDED
            new -= sign != REMOVED
        at += 1
    return body


def _mode(head: list[bytes], label: bytes) -> bytes | None:
    return next((line.removeprefix(label) for line in head if line.startswith(label)), None)


def _turned(diff: FileDiff) -> FileDiff:
    """The diff from after to before."""
    signs = {ADDED: REMOVED, REMOVED: ADDED, KEPT: KEPT}
    hunks = tuple(
        PatchHunk(
            hunk.at, hunk.new_start, hunk.old_start,
            tuple(_removed_first([dataclasses.replace(line, sign=signs[line.sign]) for line in hunk.lines])),
        )
        for hunk in diff.hunks
    )
    return FileDiff(hunks, diff.deleted, diff.created)


def _runs(lines: Iterable[PatchLine]) -> Iterator[tuple[bool, list[PatchLine]]]:
    """The kept lines, then the changed ones, then the kept ones..."""
    for kept, run in itertools.groupby(lines, lambda line: line.sign == KEPT):
        yield kept, list(run)


def _removed_first(lines: list[PatchLine]) -> list[PatchLine]:
    return [line for _kept, run in _runs(lines) for line in sorted(run, key=lambda line: line.sign == ADDED)]


def _cut(hunk: PatchHunk, chosen: Collection[int]) -> PatchHunk | None:
    if not any(line.at in chosen and line.sign != KEPT for line in hunk.lines):
        return None
    lines = [line for kept, run in _runs(hunk.lines) for line in (run if kept else _chosen_of(run, chosen))]
    return dataclasses.replace(hunk, lines=tuple(_ended(lines)))


def _chosen_of(run: list[PatchLine], chosen: Collection[int]) -> Iterator[PatchLine]:
    """A line removed and not chosen is still there; one added and not chosen is not yet. When as many lines were added as
    removed, each stands for the one of the same rank: the second alone goes to the second's place."""
    removed = [line for line in run if line.sign == REMOVED]
    added = [line for line in run if line.sign == ADDED]
    whole = all(line.at in chosen for line in run)
    pairs = zip(removed, added) if len(removed) == len(added) and not whole else [run]
    for line in itertools.chain.from_iterable(pairs):
        if line.at in chosen:
            yield line
        elif line.sign == REMOVED:
            yield dataclasses.replace(line, sign=KEPT)


def _ended(lines: list[PatchLine]) -> Iterator[PatchLine]:
    """A last line without a newline gets one when other lines now come after it."""
    last = max((index for index, line in enumerate(lines) if line.sign != REMOVED), default=-1)
    for index, line in enumerate(lines):
        if line.ended or line.sign == REMOVED or index == last:
            yield line
        elif line.sign == ADDED:
            yield dataclasses.replace(line, ended=True)
        else:
            yield dataclasses.replace(line, sign=REMOVED)
            yield dataclasses.replace(line, sign=ADDED, ended=True)


def _head(path: bytes, created: bytes | None, deleted: bytes | None) -> Iterator[bytes]:
    old, new = quoted(b"a/" + path), quoted(b"b/" + path)
    yield b"diff --git %s %s\n" % (old, new)
    if created is not None:
        yield b"new file mode %s\n" % created
    if deleted is not None:
        yield b"deleted file mode %s\n" % deleted
    yield b"--- %s\n" % (b"/dev/null" if created is not None else old)
    yield b"+++ %s\n" % (b"/dev/null" if deleted is not None else new)


def quoted(name: bytes) -> bytes:
    """As git reads a name with a space, a quote or another alphabet in a patch."""
    if _SAFE_NAME.fullmatch(name):
        return name
    return b'"%s"' % b"".join(b"%c" % byte if _SAFE_NAME.fullmatch(b"%c" % byte) else b"\\%03o" % byte for byte in name)


def _body(hunks: list[PatchHunk]) -> Iterator[bytes]:
    shift = 0  # the lines that the hunks above add
    for hunk in hunks:
        old = sum(line.sign != ADDED for line in hunk.lines)
        new = sum(line.sign != REMOVED for line in hunk.lines)
        yield b"@@ -%d,%d +%d,%d @@\n" % (hunk.old_start, old, hunk.old_start + shift + (old == 0) - (new == 0), new)
        for line in hunk.lines:
            yield line.sign + line.text + (b"\n" if line.ended else b"\n\\ No newline at end of file\n")
        shift += new - old
