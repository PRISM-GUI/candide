"""The pieces of a Python script between its `# %%` lines, as Spyder, VS Code and Jupytext have them: each can run alone in a
kernel. No window here."""

from __future__ import annotations

import itertools
import re
import textwrap
from collections.abc import Callable, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple

from candide.core.facts import Fact
from candide.core.python_source import inside_texts, parsed

_MARK = re.compile(r"^#\s*(?:%%+|In\s*\[[ \d*]*\]\s*:?)(?P<title>.*)$")  # the second as nbconvert writes it
_KIND = re.compile(r"\[(?P<kind>\w+)\]")
_LONGEST_NAME = 60
_UNUSED = ("reportUnusedExpression", "reportUnusedCallResult", "B018")  # how pyright and ruff call a value that nothing takes


class Piece(NamedTuple):
    title: str  # what its `# %%` line says, or ""
    first: int  # its lines, from 0, that line with them
    last: int
    text: str
    is_code: bool = True

    @property
    def name(self) -> str:
        """Its title, else its first line of code."""
        code = (line.strip() for line in self.text.split("\n") if not _MARK.match(line))
        said = self.title or next((line for line in code if line and not line.startswith("#")), "").strip("\"' ")
        return said if len(said) <= _LONGEST_NAME else said[: _LONGEST_NAME - 1] + "\u2026"


def pieces(text: str) -> list[Piece]:
    """In their order; none in a script without a `# %%` line. What is above the first one is a piece of its own."""
    lines = text.split("\n")
    marks = [at for at, line in enumerate(lines) if _MARK.match(line)]
    if marks and _may_be_in_a_string(lines, marks):
        marks = _outside_of_strings(text, marks)
    if not marks:
        return []
    starts = marks if marks[0] == 0 or not any(line.strip() for line in lines[: marks[0]]) else [0, *marks]
    ends = [*(start - 1 for start in starts[1:]), len(lines) - 1]
    return [_piece(lines, first, last) for first, last in zip(starts, ends)]


def _may_be_in_a_string(lines: Sequence[str], marks: Sequence[int]) -> bool:
    """Whether as many triple quotes were opened as closed above each: to read the whole script takes its time."""
    opened = {quotes: list(itertools.accumulate((line.count(quotes) for line in lines[: marks[-1]]), initial=0)) for quotes in ('"""', "'''")}
    return any(counts[at] % 2 for counts in opened.values() for at in marks)


def _outside_of_strings(text: str, marks: list[int]) -> list[int]:
    """All of them while Python cannot read the script: a string one has just begun would hide the cells below it."""
    try:
        inside = inside_texts([parsed(text)])
    except (SyntaxError, ValueError, RecursionError):
        return marks
    return [at for at in marks if at not in inside]


def _piece(lines: list[str], first: int, last: int) -> Piece:
    found = _MARK.match(lines[first])
    said = found["title"] if found else ""
    kind = _KIND.search(said)
    is_code = kind is None or kind["kind"].lower() not in ("markdown", "md", "raw")
    return Piece(_KIND.sub("", said).strip(), first, last, "\n".join(lines[first : last + 1]), is_code)


def without_shown_values(problems: list[Fact], text: str) -> list[Fact]:
    """Without those that call the last value of a piece unused: it shows among the results."""
    if not any(map(_is_of_no_use, problems)):
        return problems
    ends = {_last_code_line(piece) for piece in pieces(text) if piece.is_code}
    return [problem for problem in problems if not _is_of_no_use(problem) or problem.location.range.end.line not in ends]


def _is_of_no_use(problem: Fact) -> bool:
    return (problem.data or {}).get("code") in _UNUSED


def _last_code_line(piece: Piece) -> int:
    lines = piece.text.split("\n")
    return piece.first + max((at for at, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), default=0)


def own_text(piece: Piece) -> str:
    """Without its `# %%` line and the blank ones around it."""
    first, _, rest = piece.text.partition("\n")
    return (rest if _MARK.match(first) else piece.text).strip("\n")


def piece_at(found: Sequence[Piece], line: int) -> int | None:
    return next((at for at, piece in enumerate(found) if piece.first <= line <= piece.last), None)


def same_pieces(before: Sequence[Piece], now: Sequence[Piece]) -> dict[int, int]:
    """Which one each of `now` was in `before`, the script edited since: by their texts, else by their names, else by their order."""
    pairs: dict[int, int] = {}

    def compare(says: Sequence[Callable[[Piece], str]], old: range, new: range) -> None:
        if not says:
            pairs.update(zip(new, old))
            return
        matcher = SequenceMatcher(None, [says[0](before[at]) for at in old], [says[0](now[at]) for at in new], autojunk=False)
        for step, i, j, k, m in matcher.get_opcodes():
            if step == "equal":
                pairs.update(zip(new[k:m], old[i:j]))
            elif step == "replace":
                compare(says[1:], old[i:j], new[k:m])

    compare((lambda piece: piece.text, lambda piece: piece.name), range(len(before)), range(len(now)))
    return pairs


class Sent(NamedTuple):
    code: str
    above: int  # the lines of the script above its first one


def as_sent(text: str, first: int) -> Sent:
    """What the kernel is given for these lines. Comments stand for the lines above them: what Python says of an error then has
    the script's own line numbers. A magic for a whole cell has to be its first line: there is nothing above it."""
    lines = textwrap.dedent(text).split("\n")
    begins = next((at for at, line in enumerate(lines) if line.strip() and not line.startswith("#")), None)
    if begins is not None and lines[begins].startswith("%%"):
        return Sent("\n".join(lines[begins:]), first + begins)
    return Sent("#\n" * first + "\n".join(lines), 0)
