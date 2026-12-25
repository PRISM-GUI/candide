"""Names in the colour of what the language server knows them to be, and hints within the lines."""

import concurrent.futures
import types

import pytest

from candide.core.code_model import Coloured, Hint
from candide.core.location import Position
from candide.ui.server_looks import ServerLooks, hints_of, spans_of


def test_only_what_the_syntax_cannot_tell_is_coloured_in_bytes():
    lines = ["é = Router()", "run(é)"]
    names = [
        Coloured(0, (0, 1), "variable"),
        Coloured(0, (4, 10), "class"),
        Coloured(1, (0, 3), "function"),
        Coloured(1, (3, 4), "operator"),
        Coloured(1, (4, 5), "parameter"),
        Coloured(7, (0, 3), "class"),  # a line the text has no more
    ]
    assert spans_of(lines, names) == [(0, 5, 11, "type"), (1, 0, 3, "function"), (1, 4, 6, "parameter")]


def test_hints_are_placed_in_bytes_and_stay_short():
    assert hints_of(["é = f(1)"], [Hint(Position(0, 1), ": int"), Hint(Position(0, 6), "x" * 99), Hint(Position(4, 0), "a")]) == [
        (0, 2, ": int"),
        (0, 7, "x" * 39 + "…"),
    ]


class _Model:
    def __init__(self):
        self.settling, self.asked, self.answers = False, [], []

    def _ask(self, *what):
        self.asked.append(what)
        self.answers.append(concurrent.futures.Future())
        return self.answers[-1]

    def colours_async(self, path):
        return self._ask("colours", path)

    def hints_async(self, path, lines):
        return self._ask("hints", path, lines)


class _Shown:
    def __init__(self):
        self.spans = self.hints = None

    def set_semantic_spans(self, spans):
        self.spans = spans

    def set_inlay_hints(self, hints):
        self.hints = hints


@pytest.fixture
def looks(monkeypatch):
    waiting = []

    class _Timer:
        def __init__(self, seconds, call):
            self.seconds, self.call, self.cancelled = seconds, call, False
            waiting.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr("candide.ui.server_looks.threading.Timer", _Timer)
    text = types.SimpleNamespace(text="Router()\n", version=1)
    one = types.SimpleNamespace(model=_Model(), document=_Shown(), text=text, waiting=waiting)
    one.looks = ServerLooks(one.model, {"a.py": text}, lambda call: call())
    return one


def _rested(one):
    due = [wait for wait in one.waiting if not wait.cancelled]
    one.waiting.clear()
    for wait in due:
        wait.call()


def test_several_edits_are_one_question(looks):
    for _ in range(3):
        looks.looks.look("a.py", looks.document, hints=False)
    _rested(looks)
    assert looks.model.asked == [("colours", "a.py")] and looks.document.hints == []
    looks.model.answers[0].set_result([Coloured(0, (0, 6), "class")])
    assert looks.document.spans == [(0, 0, 6, "type")]


def test_hints_are_asked_for_when_they_are_wanted(looks):
    looks.looks.look("a.py", looks.document, hints=True)
    _rested(looks)
    assert looks.model.asked == [("colours", "a.py"), ("hints", "a.py", 2)]
    looks.model.answers[1].set_result([Hint(Position(0, 7), "x=")])
    assert looks.document.hints == [(0, 7, "x=")]


def test_an_answer_about_a_text_that_was_edited_is_dropped(looks):
    looks.looks.look("a.py", looks.document, hints=False)
    _rested(looks)
    looks.text.version = 2
    looks.model.answers[0].set_result([Coloured(0, (0, 6), "class")])
    assert looks.document.spans is None


def test_it_asks_again_while_the_server_still_reads_the_project_and_then_no_more(looks):
    looks.model.settling = True
    looks.looks.look("a.py", looks.document, hints=False)
    _rested(looks)
    assert [wait.seconds for wait in looks.waiting] == [1.0]
    _rested(looks)
    assert [wait.seconds for wait in looks.waiting] == [2.0]
    looks.model.settling = False
    _rested(looks)
    assert len(looks.model.asked) == 3 and not looks.waiting


def test_a_closed_window_asks_nothing(looks):
    looks.looks.look("a.py", looks.document, hints=False)
    looks.looks.stop()
    looks.looks.look("a.py", looks.document, hints=False)
    _rested(looks)
    assert looks.model.asked == []
