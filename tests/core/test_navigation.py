from candide.core.location import Location, Position, Range
from candide.core.navigation import History, contains, toggle_target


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
