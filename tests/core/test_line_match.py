import random
import time

import pytest

from candide.core import line_match
from candide.core.line_match import lines_before, steps

OLD = "a\nb\nc\nd\n"


@pytest.mark.parametrize(
    "new, asked, before",
    [
        (OLD, (2, 3), (2, 3)),
        ("new\n" + OLD, (3, 3), (2, 2)),
        ("new\n" + OLD, (1, 1), None),
        ("new\n" + OLD, (1, 2), (1, 1)),
        ("a\nB\nc\nd\n", (2, 2), (2, 2)),  # changed: the line it was
        ("a\nd\n", (2, 2), (4, 4)),
        ("a\nd\n", (1, 2), (1, 4)),
        ("a\nb\nc\nd\nlast\n", (5, 5), None),
        ("a\r\nb\r\nc\r\nd\r\n", (4, 9), (4, 4)),
    ],
)
def test_where_lines_were(new, asked, before):
    assert lines_before(OLD, new, *asked) == before


def test_a_text_that_was_empty_has_no_line_before_it():
    assert lines_before("", "a\nb\n", 1, 2) is None


def test_an_unchanged_line_is_always_found():
    rng = random.Random(3)
    for _ in range(300):
        old = [f"line {i}" for i in range(30)]
        new = [line for line in old if rng.random() > 0.2]
        for _ in range(4):
            new.insert(rng.randint(0, len(new)), f"new {rng.random()}")
        for number, line in enumerate(new, 1):
            found = lines_before("\n".join(old), "\n".join(new), number, number)
            if line in old:
                assert found == (old.index(line) + 1,) * 2


def _rebuilt(before, after):
    """`after`, made of what the steps say; and that they go on from one another."""
    made, a, b = [], 0, 0
    for kind, first, last, start, end in steps(before, after):
        assert (first, start) == (a, b) and (kind == "equal") == (before[first:last] == after[start:end])
        assert kind == {(True, True): kind, (True, False): "delete", (False, True): "insert"}[last > first, end > start]
        made += before[first:last] if kind == "equal" else after[start:end]
        a, b = last, end
    assert (a, b) == (len(before), len(after))
    return made


@pytest.mark.parametrize("seed", range(40))
def test_the_steps_lead_from_one_text_to_the_other(seed):
    dice = random.Random(seed)
    words = [str(n) for n in range(dice.choice([2, 30, 3000]))]
    before = dice.choices(words, k=dice.choice([0, 5, 60, 900]))
    after = [line for line in before if dice.random() > 0.2] + dice.choices(words, k=dice.choice([0, 3, 700]))
    assert _rebuilt(before, after) == after


def test_a_few_changes_in_a_long_text_are_found_exactly():
    before = [f"line {n}" if n % 4 else "" for n in range(6000)]
    after = [*before[:10], "new", *before[10:3000], *before[3002:5000], "other", *before[5001:]]
    assert [step for step in steps(before, after) if step[0] != "equal"] == [
        ("insert", 10, 10, 10, 11), ("delete", 3000, 3002, 3001, 3001), ("replace", 5000, 5001, 4999, 5000),
    ]


def test_a_text_made_to_nest_its_common_lines_is_compared_too():
    """Each line that is once in a stretch is twice in the one around it."""
    before, after = ["b"] * 600, ["a"] * 600
    for n in range(3000):
        before, after = ["b", f"u{n}", f"u{n + 1}", *before], ["a", f"u{n}", f"u{n + 1}", *after]
    started = time.process_time()
    assert _rebuilt(before, after) == after
    assert time.process_time() - started < 2.0


def test_long_texts_that_differ_much_are_compared_at_once():
    """difflib alone takes 10 s."""
    dice = random.Random(1)
    common = ["", "}", "{", "    return x;", "    }", "public:"]
    before = [dice.choice(common) if dice.random() < 0.5 else f"old {n}" for n in range(4000)]
    after = [dice.choice(common) if dice.random() < 0.5 else (f"old {n}" if dice.random() < 0.1 else f"new {n}") for n in range(4000)]
    started = time.process_time()
    assert _rebuilt(before, after) == after
    assert time.process_time() - started < 1.0


def test_a_long_text_that_is_new_is_not_compared_line_by_line(monkeypatch):
    monkeypatch.setattr(line_match.difflib, "SequenceMatcher", lambda *_args, **_more: pytest.fail("difflib reads both to the end"))
    lines = [f"{n}" for n in range(30_000)]
    assert steps([], lines) == [("insert", 0, 0, 0, 30_000)] and steps(lines, []) == [("delete", 0, 30_000, 0, 0)]
    assert steps(["other"], lines) == [("replace", 0, 1, 0, 30_000)]
