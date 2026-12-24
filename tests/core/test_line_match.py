import random

import pytest

from candide.core.line_match import lines_before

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
