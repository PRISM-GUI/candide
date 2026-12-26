"""What a kernel says could go at the caret: read here, and asked of a real one where there is one."""

import json

import pytest

from candide.core.code_model import Completion
from candide.core.edits import apply_edits
from candide.core.code_model import TextEdit
from candide.core.kernel_completions import read
from candide.core.location import Position, Range
from tests.core.test_notebook_session import _cells, real  # noqa: F401


def _said(names, start, end, types=None):
    return json.dumps({"names": names, "types": types or [None] * len(names), "start": start, "end": end})


def _span(line, start, end):
    return Range(Position(line, start), Position(line, end))


def test_the_member_alone_is_listed_whatever_the_kernel_repeats():
    code = "x = 1\né𝄞 = table.pr"
    at = len(code)
    wanted = [Completion("price", detail="instance", replaces=_span(1, 12, 14))]
    assert read(_said(["price"], at - 2, at, ["instance"]), code, at) == wanted
    assert read(_said(["table.price"], at - 8, at, ["instance"]), code, at) == wanted
    assert read(_said(["table$price"], at - 8, at, ["instance"]), code.replace(".", "$"), at) == wanted


@pytest.mark.parametrize("text", [
    "", "3", "{}", "[1]", _said(["a"], 5, 2), _said(["a"], 0, 99), _said([1, None], 0, 1), json.dumps({"names": 3, "types": [], "start": 0, "end": 1}),
    '{"names": ["a"], "types": ["b"], "start": "0", "end": 1}',
])
def test_an_answer_that_makes_no_sense_lists_nothing(text):
    assert read(text, "ab", 1) == []


def test_names_that_do_not_fit_a_line_are_left_out():
    assert [each.label for each in read(_said(["a" * 300, "b\nc", "d"], 0, 1, ["<unknown>"] * 3), "ab", 1)] == ["d"]


def test_a_real_kernel_knows_what_is_in_memory(real):  # noqa: F811
    made = "class Table: pass\ntable = Table()\nsetattr(table, 'pri' + 'ce', 3)\nkeys = {'a-key': 1, 'other': 2}"
    [cell] = _cells(made)
    real.run(cell)

    def after(code, name):
        asked = real.session.complete(code, len(code))
        real.until(asked.done)
        found = next(each for each in read(asked.result(), code, len(code)) if name in each.label)
        return apply_edits(code, [TextEdit("", found.replaces, found.insert or found.label)])

    assert after("1\ntable.pr", "price") == "1\ntable.price"
    assert after("tab", "table") == "table"
    assert after('keys["ot', "other").startswith('keys["other')
    assert after('keys["a-k', "a-key").startswith('keys["a-key')


def test_a_kernel_that_runs_a_cell_says_nothing(real):  # noqa: F811
    [ready, slow] = _cells("x = 1", "import time\ntime.sleep(60)")
    real.run(ready)
    real.session.run([slow])
    asked = real.session.complete("x", 1)
    real.until(asked.done)
    assert "busy" in str(asked.exception())
    real.session.interrupt()
    real.until(lambda: not real.session.busy)
