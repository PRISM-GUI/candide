"""Deciding one agent edit against the user's own edits, on lines of bytes (pure).

Both sides are diffed against the same base, so every edit is placed by its base lines: an
edit is kept when the user made the same one, a conflict when the user changed the lines it
touches or their neighbours, pending otherwise."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import reduce

Lines = tuple[bytes, ...]


@dataclass(frozen=True)
class Edit:
    """Base lines [i1, i2) became the other side's lines [j1, j2)."""

    i1: int
    i2: int
    j1: int
    j2: int
    old: Lines
    new: Lines


def edits(base: Lines, other: Lines) -> list[Edit]:
    # simplify: SequenceMatcher is quadratic on large, very different files (the review caps
    # files at a few MiB); switch to a Myers/histogram diff if reviews get slow.
    matcher = SequenceMatcher(None, base, other, autojunk=False)
    return [
        Edit(i1, i2, j1, j2, base[i1:i2], other[j1:j2])
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def state(edit: Edit, user_edits: list[Edit]) -> str:
    if any(_same(edit, user) for user in user_edits):
        return "kept"
    if any(_touches(edit, user) for user in user_edits):
        return "conflict"
    return "pending"


def kept(user: Lines, agent_edits: list[Edit], user_edits: list[Edit]) -> Lines:
    """`user` with the agent's pending `agent_edits` in, each moved by the user's edits before it.
    Last first, so splicing one never moves the ones still to come."""
    last_first = sorted(agent_edits, key=lambda edit: edit.i1, reverse=True)
    return reduce(lambda text, edit: _splice(text, edit, user_edits), last_first, user)


def dropped(base: Lines, agent: Lines, edit: Edit) -> Lines:
    return agent[: edit.j1] + base[edit.i1 : edit.i2] + agent[edit.j2 :]


def _same(edit: Edit, user: Edit) -> bool:
    return (edit.i1, edit.i2, edit.new) == (user.i1, user.i2, user.new)


def _touches(edit: Edit, user: Edit) -> bool:
    """Overlapping or adjacent, as closed ranges: an insertion at i touches an edit ending at i."""
    return user.i1 <= edit.i2 and edit.i1 <= user.i2


def _splice(user: Lines, edit: Edit, user_edits: list[Edit]) -> Lines:
    at = edit.i1 + sum(len(u.new) - len(u.old) for u in user_edits if u.i2 <= edit.i1)
    return user[:at] + edit.new + user[at + edit.i2 - edit.i1 :]
