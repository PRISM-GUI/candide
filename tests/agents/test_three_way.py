from candide.agents.three_way import Edit, dropped, edits, kept, state


def _lines(*texts):
    return tuple(f"{text}\n".encode() for text in texts)


BASE = _lines("a", "b", "c", "d", "e", "f")


def test_edits_of_an_insertion_and_a_deletion():
    agent = _lines("a", "x", "b", "c", "d", "f")

    insertion, deletion = edits(BASE, agent)

    assert (insertion.i1, insertion.i2, insertion.j1, insertion.j2) == (1, 1, 1, 2)
    assert (insertion.old, insertion.new) == ((), _lines("x"))
    assert (deletion.i1, deletion.i2, deletion.j1, deletion.j2) == (4, 5, 5, 5)
    assert (deletion.old, deletion.new) == (_lines("e"), ())


def test_the_same_edit_by_the_user_is_kept():
    [agent] = edits(BASE, _lines("a", "B", "c", "d", "e", "f"))
    user = edits(BASE, _lines("a", "B", "c", "d", "E", "f"))

    assert state(agent, user) == "kept"


def test_an_overlapping_or_touching_user_edit_is_a_conflict():
    [agent] = edits(BASE, _lines("a", "b", "C", "d", "e", "f"))

    for user_text in (
        _lines("a", "b", "mine", "d", "e", "f"),  # same line
        _lines("a", "B", "c", "d", "e", "f"),  # the line before
        _lines("a", "b", "c", "D", "e", "f"),  # the line after
    ):
        assert state(agent, edits(BASE, user_text)) == "conflict"


def test_an_insertion_conflicts_with_a_user_edit_at_its_point():
    [agent] = edits(BASE, _lines("a", "b", "x", "c", "d", "e", "f"))

    assert state(agent, edits(BASE, _lines("a", "b", "y", "c", "d", "e", "f"))) == "conflict"
    assert state(agent, edits(BASE, _lines("a", "B", "c", "d", "e", "f"))) == "conflict"
    assert state(agent, edits(BASE, _lines("a", "b", "c", "d", "E", "f"))) == "pending"


def test_kept_splices_after_the_user_edits_before_it():
    [agent] = edits(BASE, _lines("a", "b", "c", "d", "E", "f"))
    user_text = _lines("top", "top", "a", "b", "c", "d", "e", "f")

    assert kept(user_text, [agent], edits(BASE, user_text)) == _lines(
        "top", "top", "a", "b", "c", "d", "E", "f"
    )


def test_kept_applies_several_edits_each_at_its_own_offset():
    agent = edits(BASE, _lines("a", "x", "y", "b", "c", "d", "f"))
    user_text = _lines("a", "b", "c", "mine", "mine", "d", "e", "f")

    assert kept(user_text, agent, edits(BASE, user_text)) == _lines(
        "a", "x", "y", "b", "c", "mine", "mine", "d", "f"
    )


def test_dropped_puts_the_base_lines_back_in_the_agent_text():
    agent_text = _lines("a", "x", "b", "c", "d", "f")
    insertion, deletion = edits(BASE, agent_text)

    assert dropped(BASE, agent_text, deletion) == _lines("a", "x", "b", "c", "d", "e", "f")
    assert dropped(BASE, agent_text, insertion) == _lines("a", "b", "c", "d", "f")


def test_an_edit_is_plain_data():
    assert Edit(0, 1, 0, 0, _lines("a"), ()) == Edit(0, 1, 0, 0, _lines("a"), ())
