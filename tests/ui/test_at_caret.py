import concurrent.futures
import time

import pytest

from candide.core.code_model import Signature
from candide.core.location import Position, Range
from candide.ui.at_caret import AtCaret


class _Document:
    def __init__(self):
        self.text, self.caret, self.uses, self.call_hint, self.hint = "", (0, 0), [], None, None

    def set_uses(self, uses):
        self.uses = uses

    def set_call_hint(self, at, text, lit, note):
        self.call_hint, self.hint = text, (at, lit, note)

    def end_call_hint(self):
        self.call_hint = self.hint = None


class _Model:
    def __init__(self):
        self.calls, self.names = [], []  # (the place, the answer to come)

    def signature_async(self, loc):
        return self._asked(self.calls, loc)

    def uses_async(self, loc):
        return self._asked(self.names, loc)

    def _asked(self, kept, loc):
        kept.append((loc, concurrent.futures.Future()))
        return kept[-1][1]


@pytest.fixture
def place():
    model, posted = _Model(), []
    at = AtCaret(model, posted.append, rest=0.0)
    document = _Document()

    def type_to(text):
        document.text, document.caret = text, (text.count("\n"), len(text.rpartition("\n")[2].encode()))
        at.moved("a.py", document)

    def run_posted(count):
        """Once that many calls are there: the rest ends on a thread of its own."""
        for _ in range(500):
            if len(posted) >= count:
                break
            time.sleep(0.01)
        while posted:
            posted.pop(0)()

    yield at, model, document, type_to, run_posted
    at.left()


AREA = Signature("area(width, height)", (5, 10), "Of a box.")


def test_a_bracket_typed_shows_what_the_call_takes(place):
    _at, model, document, type_to, _run = place

    type_to("é = area(")
    model.calls[0][1].set_result(AREA)
    _run(1)

    assert model.calls[0][0].range.start == Position(0, 9)
    assert (document.call_hint, document.hint) == ("area(width, height)", ((0, 9), (5, 10), "Of a box."))


def test_the_next_argument_asks_again_and_the_end_of_the_call_takes_it_away(place):
    _at, model, document, type_to, run = place
    type_to("area(")
    model.calls[0][1].set_result(AREA)
    run(1)

    type_to("area(1, ")
    assert len(model.calls) == 2
    type_to("area(1, 2)")
    model.calls[1][1].set_result(AREA)
    run(1)

    assert document.call_hint is None


def test_the_answer_to_an_older_question_is_dropped(place):
    _at, model, document, type_to, run = place
    type_to("area(")
    type_to("area(b(")
    model.calls[1][1].set_result(Signature("b()"))
    model.calls[0][1].set_result(AREA)
    run(2)

    assert document.call_hint == "b()"


def test_once_taken_away_it_stays_away_until_another_bracket_or_comma(place):
    _at, model, document, type_to, run = place
    type_to("area(")
    model.calls[0][1].set_result(AREA)
    run(1)
    document.end_call_hint()  # Escape

    type_to("area(1")
    assert len(model.calls) == 1
    type_to("area(1,")
    assert len(model.calls) == 2


def test_moving_into_a_call_asks_nothing_until_the_user_does(place):
    at, model, document, type_to, _run = place
    type_to("area(1)")
    document.caret = (0, 5)
    at.moved("a.py", document)

    assert model.calls == []
    assert at.say_call("a.py", document) and len(model.calls) == 1
    document.caret = (0, 0)
    assert not at.say_call("a.py", document)


def test_a_signature_without_its_name_gets_it(place):
    _at, model, document, type_to, run = place
    type_to("área(")
    model.calls[0][1].set_result(Signature("(é, b)", (4, 5)))
    run(1)

    assert document.call_hint == "área(é, b)" and document.hint[1] == (10, 11)


def _use(line, begin, end):
    return Range(Position(line, begin), Position(line, end))


def test_a_name_the_caret_rests_on_is_lit_where_it_is_used(place):
    at, model, document, type_to, run = place
    document.text, document.caret = "é = 1\né + 2\n", (1, 0)
    at.moved("a.py", document)
    run(1)
    model.names[0][1].set_result([_use(0, 0, 1), _use(1, 0, 1)])
    run(1)
    assert document.uses == [(0, 0, 2), (1, 0, 2)]

    document.caret = (1, 2)  # still on it
    at.moved("a.py", document)
    assert document.uses and len(model.names) == 1

    document.caret = (1, 4)
    at.moved("a.py", document)
    assert document.uses == []


def test_a_name_used_once_is_not_lit(place):
    _at, model, document, type_to, run = place
    type_to("alone")
    run(1)
    model.names[0][1].set_result([_use(0, 0, 5)])
    run(1)

    assert document.uses == []


def test_another_file_shown_drops_what_was_asked(place):
    at, model, document, type_to, run = place
    type_to("area(")
    at.left()
    model.calls[0][1].set_result(AREA)
    run(1)

    assert document.call_hint is None
