"""The lanes beside a list of commits."""

from candide.core.commit_lanes import CommitLanes


def rows(*commits):
    lanes = CommitLanes()
    return [lanes.row(sha, parents.split()) for sha, parents in commits]


def spans(row):
    return {(a, b, span) for a, b, span, _color in row.lines}


def test_a_straight_history_is_one_lane():
    first, middle, last = rows(("c", "b"), ("b", "a"), ("a", ""))
    assert [row.dot for row in (first, middle, last)] == [0, 0, 0]
    assert spans(first) == {(0, 0, "below")}
    assert spans(middle) == {(0, 0, "above"), (0, 0, "below")}
    assert spans(last) == {(0, 0, "above")}
    assert len({row.color for row in (first, middle, last)}) == 1


def test_a_merge_opens_a_lane_that_joins_again_where_the_branch_began():
    merge, side, main, base = rows(("m", "a b"), ("b", "base"), ("a", "base"), ("base", ""))
    assert spans(merge) == {(0, 0, "below"), (0, 1, "below")}
    assert (side.dot, spans(side)) == (1, {(0, 0, "through"), (1, 1, "above"), (1, 1, "below")})
    assert (main.dot, spans(main)) == (0, {(1, 1, "through"), (0, 0, "above"), (0, 1, "below")})
    assert spans(base) == {(1, 1, "above")}
    assert side.color != main.color


def test_two_branches_have_a_lane_each_and_a_free_one_is_used_again():
    x, y, z = rows(("x", ""), ("y", "z"), ("z", ""))
    assert (x.dot, x.lines) == (0, ())
    assert (y.dot, z.dot) == (0, 0)


def test_every_line_meets_the_next_row():
    history = rows(("m2", "m1 f2"), ("f2", "f1"), ("m1", "a f1"), ("t", "a"), ("f1", "a"), ("a", "r"), ("r", ""))
    for upper, lower in zip(history, history[1:]):
        leaving = {b for _a, b, span, _c in upper.lines if span in ("through", "below")}
        entering = {a for a, _b, span, _c in lower.lines if span in ("through", "above")}
        assert leaving == entering


def test_a_commit_with_the_same_parent_twice_has_one_line_to_it():
    merge, _ = rows(("m", "a a"), ("a", ""))
    assert len(merge.lines) == 1
