"""Deciding one agent edit against the user's own edits, on lines of bytes (pure).

Both sides are diffed against the same base, so every edit is placed by its base lines: an
edit is kept when the user made the same one, a conflict when the user changed the lines it
touches or their neighbours, pending otherwise. The answer is checked in the agent's text too
(see `state`)."""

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
    """The changes from `base` to `other`, a pure insertion or deletion slid to the top of its
    run of equal lines: difflib picks any place in such a run, and its pick moves with edits
    elsewhere, so "the same edit" on two diffs would not otherwise sit at the same place."""
    # simplify: SequenceMatcher is quadratic on large, very different files (the review caps
    # files at a few MiB); switch to a Myers/histogram diff if reviews get slow.
    matcher = SequenceMatcher(None, base, other, autojunk=False)
    changed = [op[1:] for op in matcher.get_opcodes() if op[0] != "equal"]
    floors = [(0, 0), *((i2 + 1, j2 + 1) for _, i2, _, j2 in changed)]
    spans = [_slid_up(base, other, span, floor) for span, floor in zip(changed, floors)]
    return [Edit(i1, i2, j1, j2, base[i1:i2], other[j1:j2]) for i1, i2, j1, j2 in spans]


def _slid_up(base: Lines, other: Lines, span, floor) -> tuple[int, int, int, int]:
    """Git's slider rule: while the line above equals the edit's last line, the same edit can
    start one line higher. It rises at most to `floor`: line 0 for the first edit, else one
    line below where difflib ended the edit before (in base and in `other`), measured before
    that edit slid. So at least one equal line stays between two edits, or they would share a
    base point and splice in either order."""
    i1, i2, j1, j2 = span
    if i1 != i2 and j1 != j2:
        return span
    side, low, high = (base, i1, i2) if j1 == j2 else (other, j1, j2)
    rise = 0
    while i1 - rise > floor[0] and j1 - rise > floor[1] and side[low - rise - 1] == side[high - rise - 1]:
        rise += 1
    return i1 - rise, i2 - rise, j1 - rise, j2 - rise


def state(edit: Edit, user_edits: list[Edit], agent_to_user: list[Edit]) -> str:
    """Decided twice: against the user's edits of the base, and in the agent's text against
    what turns it into the user's. A run of equal lines can still pair lines differently on
    the two diffs; when the answers differ the place is ambiguous, so it is a conflict, never
    a hunk applied twice or one hidden as kept."""
    on_base = _on_base(edit, user_edits)
    return on_base if on_base == _on_agent(edit, agent_to_user) else "conflict"


def _on_base(edit: Edit, user_edits: list[Edit]) -> str:
    if any(_same(edit, user) for user in user_edits):
        return "kept"
    if any(_touches(edit, user) for user in user_edits):
        return "conflict"
    return "pending"


def _on_agent(edit: Edit, agent_to_user: list[Edit]) -> str:
    """The user's text still lacks the edit when turning the agent's into it undoes exactly it."""
    undo = Edit(edit.j1, edit.j2, edit.i1, edit.i2, edit.new, edit.old)
    if any((other.i1, other.i2, other.new) == (undo.i1, undo.i2, undo.new) for other in agent_to_user):
        return "pending"
    return "conflict" if any(_touches(undo, other) for other in agent_to_user) else "kept"


def kept(user: Lines, agent_edits: list[Edit], user_edits: list[Edit]) -> Lines:
    """`user` with the agent's pending `agent_edits` in, each moved by the user's edits before it.
    Last first, so splicing one never moves the ones still to come."""
    last_first = sorted(agent_edits, key=lambda edit: edit.i1, reverse=True)
    return reduce(lambda text, edit: _splice(text, edit, user_edits), last_first, user)


def dropped(base: Lines, agent: Lines, agent_edits: list[Edit]) -> Lines:
    """`agent` without its `agent_edits`, the last taken out first, as in `kept`."""
    last_first = sorted(agent_edits, key=lambda edit: edit.j1, reverse=True)
    return reduce(lambda text, edit: text[: edit.j1] + base[edit.i1 : edit.i2] + text[edit.j2 :], last_first, agent)


def _same(edit: Edit, user: Edit) -> bool:
    return (edit.i1, edit.i2, edit.new) == (user.i1, user.i2, user.new)


def _touches(edit: Edit, user: Edit) -> bool:
    """Overlapping or adjacent, as closed ranges: an insertion at i touches an edit ending at i.
    simplify: a change right next to a user edit (no shared line) is a conflict too, as in git's
    merges; it could be spliced, but the agent-to-user diff merges the two into one edit, so
    `_on_agent` would still disagree. Telling them apart needs that diff split at base points."""
    return user.i1 <= edit.i2 and edit.i1 <= user.i2


def _splice(user: Lines, edit: Edit, user_edits: list[Edit]) -> Lines:
    at = edit.i1 + sum(len(u.new) - len(u.old) for u in user_edits if u.i2 <= edit.i1)
    return user[:at] + edit.new + user[at + edit.i2 - edit.i1 :]
