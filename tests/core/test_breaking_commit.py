"""Which commit broke a test, from what the commits of a history tell."""

import random

import pytest

from candide.core.breaking_commit import Commit, search


def _history(count: int) -> list[Commit]:
    """`count` commits, newest first."""
    return [Commit(f"{index + 1:040x}", f"2026-01-{index % 28 + 1:02d}", f"commit {index}") for index in range(count)]


def _where(history: list[Commit], broken_from: int, unknown: frozenset[str] = frozenset()):
    """`passes` for a history whose `broken_from` newest commits fail and whose older ones pass, those in `unknown`
    telling nothing; and what was asked."""
    asked: list[str] = []

    def passes(commit: Commit) -> bool | None:
        asked.append(commit.sha)
        if commit.sha in unknown:
            return None
        return history.index(commit) >= broken_from

    return passes, asked


@pytest.mark.parametrize("count", [1, 2, 3, 40])
def test_the_commit_that_broke_it_is_found_at_every_place(count):
    history = _history(count)
    for broken_from in range(1, count + 1):
        passes, asked = _where(history, broken_from)
        found = search(history, passes)
        culprit = history[broken_from - 1]
        assert found.tried == len(asked) == len(set(asked))
        if broken_from < count:
            assert found.broke == (culprit,) and found.passes == history[broken_from]
            assert found.said == f"{culprit.sha[:8]} of {culprit.date} broke it: {culprit.subject}"
        elif count == 1:
            assert found.broke == () and found.passes is None and found.said == "There is no older commit to try"
        else:
            oldest = history[-1]
            assert found.broke == () and found.passes is None
            assert found.said == f"It fails on the {len(asked)} commits that could run it, back to {oldest.sha[:8]} of {oldest.date}"


def test_the_sentence_that_says_it_passes_in_the_last_commit():
    found = search(_history(4), lambda _commit: True)
    assert found == ((), _history(4)[0], 1, "It passes in a copy of the last commit: what breaks it is not committed yet")


def test_the_sentence_that_says_it_could_not_run_in_the_last_commit():
    found = search(_history(4), lambda _commit: None)
    assert found == ((), None, 1, "It could not run in a copy of the last commit")


def test_the_sentence_that_says_none_of_the_older_ones_can_run_it():
    history = _history(4)
    found = search(history, lambda commit: False if commit is history[0] else None)
    assert found.broke == () and found.passes is None and found.tried == 4
    assert found.said == "No older commit could run it"


def test_the_sentence_that_names_the_commits_that_could_not_be_tried():
    history = _history(6)
    unknown = frozenset({history[1].sha, history[2].sha})
    found = search(history, _where(history, 1, unknown)[0])
    assert found.broke == (history[0], history[1], history[2]) and found.passes == history[3]
    named = ", ".join(commit.sha[:8] for commit in found.broke)
    assert found.said == f"One of 3 commits broke it, those between could not run it: {named}"


def test_at_most_five_commits_are_named():
    history = _history(9)
    unknown = frozenset(commit.sha for commit in history[1:7])
    found = search(history, _where(history, 1, unknown)[0])
    assert len(found.broke) == 7
    assert found.said.partition(": ")[2].split(", ") == [commit.sha[:8] for commit in history[:5]]


@pytest.mark.parametrize("seed", range(200))
def test_a_history_where_some_commits_tell_nothing(seed):
    drawn = random.Random(seed)
    count = drawn.randint(1, 40)
    history = _history(count)
    broken_from = drawn.randint(1, count)
    unknown = frozenset(commit.sha for commit in history if drawn.random() < 0.3)
    passes, asked = _where(history, broken_from, unknown)
    found = search(history, passes)
    culprit = history[broken_from - 1]
    assert found.tried == len(asked) == len(set(asked))
    passing = None if found.passes is None else history.index(found.passes)
    for member in found.broke:
        index = history.index(member)
        assert member.sha in unknown or index < broken_from  # it did not pass where it was asked
        assert passing is None or index < passing  # none is older than one that passes
    if found.broke:
        assert culprit in found.broke and found.passes is not None
        assert found.said.endswith(f"broke it: {culprit.subject}") or found.said.startswith("One of ")
    else:
        one = f"{culprit.sha[:8]} of {culprit.date} broke it: {culprit.subject}"
        assert found.said in (one, "It could not run in a copy of the last commit", "There is no older commit to try") or found.said.startswith(
            ("It fails on the ", "No older commit could run it")
        )


def test_a_history_of_a_thousand_commits_needs_about_twenty_runs():
    history = _history(1000)
    for broken_from in (1, 2, 501, 999, 1000):
        assert search(history, _where(history, broken_from)[0]).tried <= 22


def test_there_is_nothing_to_walk_through():
    assert search([], lambda _commit: True) == ((), None, 0, "No older commit could run it")
