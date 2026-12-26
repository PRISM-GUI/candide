from candide.core.location import Location, Position, Range
from candide.core.navigation import EditedPlaces, History, contains, toggle_target


def _loc(path, line, char):
    return Location(path, Range(Position(line, char), Position(line, char)))


def test_contains_at_the_boundaries():
    r = Range(Position(1, 2), Position(1, 5))
    assert contains(r, Position(1, 2))
    assert contains(r, Position(1, 5))
    assert contains(r, Position(1, 3))
    assert not contains(r, Position(1, 1))
    assert not contains(r, Position(1, 6))


def test_contains_across_lines():
    r = Range(Position(1, 2), Position(2, 0))
    assert contains(r, Position(1, 3))
    assert not contains(r, Position(2, 1))


def test_from_a_use_the_target_is_the_definition():
    caret = _loc("a.py", 3, 0)
    definition = _loc("a.py", 1, 4)
    declaration = _loc("a.py", 1, 0)

    assert toggle_target(caret, [definition], [declaration]) == definition


def test_from_inside_the_definition_the_target_is_the_declaration():
    definition = _loc("a.py", 1, 4)
    declaration = _loc("a.py", 1, 0)
    caret = _loc("a.py", 1, 4)

    assert toggle_target(caret, [definition], [declaration]) == declaration


def test_from_inside_the_definition_with_no_declaration_gives_none():
    definition = _loc("a.py", 1, 4)
    caret = _loc("a.py", 1, 4)

    assert toggle_target(caret, [definition], []) is None


def test_definition_equal_declaration_is_none_from_inside():
    symbol = _loc("a.py", 1, 4)

    assert toggle_target(symbol, [symbol], [symbol]) is None


def test_definition_equal_declaration_gives_the_symbol_from_a_use():
    symbol = _loc("a.py", 1, 4)
    caret = _loc("a.py", 3, 0)

    assert toggle_target(caret, [symbol], [symbol]) == symbol


def test_empty_lists_give_none():
    caret = _loc("a.py", 3, 0)

    assert toggle_target(caret, [], []) is None


def test_jump_back_forward_round_trip():
    history = History()
    a, b = _loc("a.py", 1, 0), _loc("b.py", 1, 0)

    history.jumped(a)
    assert history.back(b) == a
    assert history.forward(a) == b


def test_a_new_jump_clears_forward():
    history = History()
    a, c = _loc("a.py", 1, 0), _loc("c.py", 1, 0)

    history.jumped(a)
    history.back(_loc("b.py", 1, 0))
    assert history.can_forward

    history.jumped(c)

    assert not history.can_forward


def test_the_limit_drops_the_oldest():
    history = History(limit=2)
    a, b, c = _loc("a.py", 1, 0), _loc("b.py", 1, 0), _loc("c.py", 1, 0)

    history.jumped(a)
    history.jumped(b)
    history.jumped(c)

    assert history.back(_loc("d.py", 1, 0)) == c
    assert history.back(_loc("d.py", 1, 0)) == b
    assert not history.can_back


def test_back_and_forward_on_empty_give_none():
    history = History()
    a = _loc("a.py", 1, 0)

    assert history.back(a) is None
    assert history.forward(a) is None
    assert not history.can_back


def test_back_from_a_page_without_a_caret_leads_back_and_forward_does_not_lead_there():
    history = History()
    history.jumped(_loc("a.py", 1, 0))
    assert history.back(None) == _loc("a.py", 1, 0)
    assert history.forward(_loc("a.py", 1, 0)) is None


def _edited(*edits) -> EditedPlaces:
    places = EditedPlaces()
    for edit in edits:
        places.edited(*edit)
    return places


def test_the_last_edits_are_gone_through_from_the_latest_and_what_is_near_is_one_place():
    places = _edited(("a.py", 5, 1, 100), ("a.py", 7, 2, 100), ("b.py", 1, 0, 9), ("a.py", 50, 3, 100))
    assert places.back("c.py", 0) == ("a.py", 50, 3)
    assert places.back("a.py", 50) == ("b.py", 1, 0)
    assert places.back("b.py", 1) == ("a.py", 7, 2)
    assert places.back("a.py", 7) == ("a.py", 50, 3)
    assert EditedPlaces().back("a.py", 1) is None
    assert _edited(("a.py", 5, 1, 9)).back("a.py", 5) == ("a.py", 5, 1)


def test_lines_typed_or_removed_above_a_place_move_it():
    assert _edited(("a.py", 50, 1, 100), ("a.py", 23, 0, 103)).back("a.py", 23) == ("a.py", 53, 1)
    assert _edited(("a.py", 50, 1, 100), ("a.py", 20, 0, 90)).back("a.py", 20) == ("a.py", 40, 1)
    assert _edited(("a.py", 50, 1, 100), ("a.py", 80, 0, 90)).back("a.py", 80) == ("a.py", 50, 1)
    assert _edited(("b.py", 50, 1, 100), ("a.py", 1, 0, 20), ("a.py", 9, 0, 28)).back("a.py", 9) == ("b.py", 50, 1)


def test_a_renamed_file_keeps_its_places():
    places = _edited(("a.py", 5, 1, 9))
    places.renamed("a.py", "z.py")
    assert places.back(None, -1) == ("z.py", 5, 1)
