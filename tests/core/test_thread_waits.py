import pytest

from candide.core.debugger import ThreadInfo
from candide.core.thread_waits import Wait, circle, names_of, said_of, said_of_circle


def _name(thread: int) -> str:
    return f"thread {thread}"


@pytest.mark.parametrize(
    ("holders", "expected"),
    [
        ({}, ()),
        ({1: 2, 3: 2}, ()),
        ({1: None, 2: 1}, ()),
        ({1: 2, 2: 1}, (1, 2)),
        ({5: 1, 1: 2, 2: 3, 3: 1}, (1, 2, 3)),
        ({4: 4}, (4,)),
        ({4: 5, 5: 5}, (5,)),
    ],
    ids=[
        "none",
        "two wait for one that runs",
        "no holder known",
        "two",
        "three, and one more behind them",
        "itself",
        "behind one that has it itself",
    ],
)
def test_a_circle_is_found(holders, expected):
    assert circle([Wait(thread, "lock", holder=holder) for thread, holder in holders.items()]) == expected


@pytest.mark.parametrize(
    ("wait", "text"),
    [
        (Wait(1, "lock", "journal", 2), "waits for journal, which thread 2 has"),
        (Wait(1, "lock", "", 2), "waits for a lock, which thread 2 has"),
        (Wait(1, "lock", "journal"), "waits for journal"),
        (Wait(1, "lock", "journal", 1), "waits for journal, which it has itself"),
        (Wait(1, "notification"), "waits for a notification"),
        (Wait(1, "end"), "waits for a thread to end"),
    ],
)
def test_a_wait_in_words(wait, text):
    assert said_of(wait, _name) == text


def test_a_deadlock_in_words():
    waits = [Wait(1, "lock", "journal", 2), Wait(2, "lock", "", 1), Wait(3, "lock", "journal", 3)]
    assert said_of_circle((1, 2), waits, _name) == "Deadlock: thread 1 waits for journal, thread 2 waits for a lock: each is had by the next one"
    assert said_of_circle((3,), waits, _name) == "Deadlock: thread 3 waits for journal, which it has itself"
    assert said_of_circle((), waits, _name) == ""


def test_threads_of_one_name_have_their_number_in_the_list():
    assert names_of([ThreadInfo(7, "app"), ThreadInfo(9, "disk"), ThreadInfo(12, "app")]) == {7: "app #1", 9: "disk", 12: "app #3"}
