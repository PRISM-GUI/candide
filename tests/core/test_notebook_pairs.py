"""Which cell is which in another version of a notebook."""

import random

from candide.core.notebook_pairs import Pair, pairs


def _cells(*told):
    """Each a source, or (name, source)."""
    return [{"cell_type": "code", "source": each} if isinstance(each, str) else {"cell_type": "code", "id": each[0], "source": each[1]} for each in told]


def test_a_cell_that_was_moved_is_told_by_its_name_even_changed():
    before = _cells(("1", "a = 1"), ("2", "b"), ("3", "c"))
    assert pairs(before, _cells(("2", "b"), ("3", "c"), ("1", "nothing alike"))) == [Pair(1, 0), Pair(2, 1), Pair(0, 2, moved=True)]


def test_without_names_it_is_told_by_its_text():
    before = _cells("import os", "b", "c", "")
    assert pairs(before, _cells("b", "c", "import os", "")) == [Pair(1, 0), Pair(2, 1), Pair(0, 2, moved=True), Pair(3, 3)]
    assert pairs(before, _cells("", "import os", "b", "c")) == [Pair(0, 1), Pair(1, 2), Pair(2, 3)]  # an empty cell is any


def test_a_moved_cell_is_not_taken_for_the_one_that_changed_where_it_was():
    before = _cells("x = load(1)", "y = load(2)", "a", "end")
    assert pairs(before, _cells("x = load(3)", "a", "end", "x = load(1)")) == [Pair(1, 0), Pair(2, 1), Pair(3, 2), Pair(0, 3, moved=True)]


def test_as_few_as_can_be_were_moved():
    before, after = _cells(*"tacd"), _cells(*"ancxtd")
    assert [pair for pair in pairs(before, after) if pair.moved] == [Pair(0, 4, moved=True)]


def test_a_name_counts_more_than_a_text():
    before, after = _cells(("1", "z"), ("2", "a")), _cells(("3", "z"), ("2", "a"), ("1", "b"))
    assert [(pair.old, pair.new) for pair in pairs(before, after)] == [(1, 1), (0, 2)]


def test_the_same_text_twice_is_moved_once():
    before = _cells("show()", "a", "b")
    assert [pair for pair in pairs(before, _cells("a", "b", "show()", "show()")) if pair.moved] == [Pair(0, 2, moved=True)]


def test_each_cell_is_in_one_pair_at_most_and_those_that_stayed_are_in_order():
    dice = random.Random(3)
    for _ in range(300):
        before, after = (_cells(*(((name, text) if dice.random() < 0.8 else text) for name, text in
                                  ((dice.choice("abcdef"), dice.choice(["", "x", "y = 1", "y = 2", "z"])) for _ in range(dice.randrange(7))))) for _ in range(2))
        found = pairs(before, after)
        assert len({pair.old for pair in found}) == len({pair.new for pair in found}) == len(found)
        stayed = [pair.old for pair in found if not pair.moved]
        assert stayed == sorted(stayed)
