"""Which commit broke a test: the commits of a history walked with what a copy of the repository tells at each of them."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import NamedTuple

_SHOWN = 8  # letters of a sha in a sentence
_NAMED = 5  # commits named when several of them could have broken it
_IN_A_ROW = 3  # commits that do not tell, tried one after the other before going on doubling
_NO_OLDER = "No older commit could run it"
MOST_WORD = 300  # letters of what a tool said, in a sentence


class Commit(NamedTuple):
    sha: str
    date: str  # "2026-12-24"
    subject: str


class Found(NamedTuple):
    # One: the commit. More, newest first: one of them, those between could not be tried. Empty: `said` tells why.
    broke: tuple[Commit, ...]
    passes: Commit | None  # the newest one where the test passes, before `broke`
    tried: int
    said: str  # one sentence for the user and for an agent


def search(commits: Sequence[Commit], passes: Callable[[Commit], bool | None]) -> Found:
    """Which of the commits broke it, asked through `passes`, which says True, False, or None when that commit does not
    tell. `commits` are newest first, the first being the one checked out. No commit is asked about twice."""
    answers: dict[int, bool | None] = {}

    def ask(index: int) -> bool | None:
        if index not in answers:
            answers[index] = passes(commits[index])
        return answers[index]

    def told(broke: tuple[Commit, ...], passed: Commit | None, said: str) -> Found:
        return Found(broke, passed, len(answers), said)

    if not commits:
        return told((), None, _NO_OLDER)
    at_head = ask(0)
    if at_head is True:  # what breaks it is not committed
        return told((), commits[0], "It passes in a copy of the last commit: what breaks it is not committed yet")
    if at_head is None:
        return told((), None, "It could not run in a copy of the last commit")
    if len(commits) == 1:
        return told((), None, "There is no older commit to try")
    passing = _first_passing(ask, answers, len(commits) - 1)
    if passing is None:
        return told((), None, _why_none_passes(commits, answers))
    failing = max(index for index, answer in answers.items() if answer is False and index < passing)
    failing, passing = _narrow(ask, answers, failing, passing)
    broke = tuple(commits[failing:passing])
    return told(broke, commits[passing], _said_of(broke))


def _first_passing(ask: Callable[[int], bool | None], answers: dict[int, bool | None], oldest: int) -> int | None:
    """The newest commit older than the last one where the test passes, going back 1, 2, 4… commits, then the oldest."""
    back = 1
    while back <= oldest:
        if (found := _a_run(ask, back, oldest)) is not None:
            return found
        back *= 2
    if oldest in answers:  # tried already, and it does not pass
        return None
    return oldest if ask(oldest) is True else None


def _a_run(ask: Callable[[int], bool | None], back: int, oldest: int) -> int | None:
    """`back` and, while they do not tell, the next older ones: at most three. The one that passes, if any."""
    for index in range(back, min(back + _IN_A_ROW, oldest + 1)):
        answer = ask(index)
        if answer is not None:
            return index if answer else None
    return None


def _narrow(ask: Callable[[int], bool | None], answers: dict[int, bool | None], failing: int, passing: int) -> tuple[int, int]:
    """Closer, a try at a time, until every commit between the one that fails and the one that passes was tried."""
    while untried := [index for index in range(failing + 1, passing) if index not in answers]:
        middle = (failing + passing) // 2
        index = min(untried, key=lambda each: (abs(each - middle), each))
        answer = ask(index)
        if answer is True:
            passing = index
        elif answer is False:
            failing = index
    return failing, passing


def _why_none_passes(commits: Sequence[Commit], answers: dict[int, bool | None]) -> str:
    """What to say of a test that passes on no commit that was tried."""
    told = [index for index, answer in answers.items() if answer is not None and index > 0]
    if not told:
        return _NO_OLDER
    return f"It fails on the {len(told) + 1} commits that could run it, back to {_when(commits[max(told)])}"


def _said_of(broke: Sequence[Commit]) -> str:
    if len(broke) == 1:
        return f"{_when(broke[0])} broke it: {broke[0].subject}"
    named = ", ".join(commit.sha[:_SHOWN] for commit in broke[:_NAMED])
    return f"One of {len(broke)} commits broke it, those between could not run it: {named}"


def _when(commit: Commit) -> str:
    return f"{commit.sha[:_SHOWN]} of {commit.date}"
