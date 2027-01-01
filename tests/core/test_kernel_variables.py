"""What a kernel says it has in memory. The helper is run here by this Python, and by a real kernel where there is one."""

import datetime
import json
import pathlib
import runpy
import types

import pytest

from candide.core import kernel_variables
from candide.core.kernel_variables import ALL, Variable, read, written, written_said
from tests.core.test_notebook_session import _cells, _text, real, window  # noqa: F401

HELPER = runpy.run_path(str(kernel_variables._LISTS))
WRITER = runpy.run_path(str(kernel_variables._WRITES))


def _of(**names):
    said = HELPER["variables"](types.SimpleNamespace(user_ns=names, user_ns_hidden={}))
    return [tuple(each) for each in read(said)]


class Slow:
    """Nothing of it may run."""

    def _no(self, *_args):
        raise AssertionError("it ran")

    __repr__ = __str__ = __len__ = __iter__ = __bool__ = _no
    shape = property(_no)
    __class__ = property(_no)


class SlowList(list):
    __len__ = __iter__ = __repr__ = Slow._no


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (3, ("int", "", "3", False)),
        (2**9000, ("int", "", "an integer of 9001 bits", False)),
        (None, ("NoneType", "", "None", False)),
        ("a\nb", ("str", "3", r"'a\nb'", False)),
        ([1, "two", [3]], ("list", "3", "[1, 'two', <list>]", True)),
        ((), ("tuple", "0", "()", False)),
        ({"a": 1.5}, ("dict", "1", "{'a': 1.5}", True)),
        (range(9), ("range", "", "", False)),
        (list(range(100)), ("list", "100", "[0, 1, 2, 3, 4, 5, 6, 7, …]", True)),
        (datetime.date(2026, 1, 2), ("date", "", "2026-01-02", False)),
        (lambda: Slow(), ("Slow", "", "", False)),
        (lambda: SlowList([1]), ("SlowList", "1", "[1]", True)),
        (lambda: [Slow()], ("list", "1", "[<Slow>]", True)),
    ],
)
def test_a_value_is_said_in_short(value, said):
    made = value() if isinstance(value, types.LambdaType) else value  # pytest would look into those that must not be
    assert _of(x=made) == [("x", *said)]


def test_a_long_text_is_cut():
    ((_name, _kind, size, value, _opens),) = _of(x="a" * 10_000_000)
    assert size == "10000000" and len(value) <= 120


def test_modules_functions_classes_and_hidden_names_are_left_out():
    assert _of(json=json, f=lambda: 1, C=Slow, _private=1, print=print, x=1) == [("x", "int", "", "1", False)]


def test_arrays():
    numpy = pytest.importorskip("numpy")
    said = _of(
        few=numpy.array([1.5, 2, numpy.nan]), many=numpy.arange(12.0).reshape(4, 3), cube=numpy.zeros((2, 3, 4), "i2"), none=numpy.zeros((0, 3)),
        one=numpy.float64(2.5), text=numpy.array(["a", "b"]),
    )
    assert [each[2:] for each in said] == [
        ("3", "float64: 1.5, 2, nan", True), ("4 × 3", "float64, 0 to 11", True), ("2 × 3 × 4", "int16, 0 to 0", False), ("0 × 3", "float64", False),
        ("", "2.5", False), ("2", "<U1", True),
    ]


def test_frames():
    pandas = pytest.importorskip("pandas")
    frame = pandas.DataFrame({"hour": [1, 2], "speed": [3.0, 4.0]})
    assert [each[1:] for each in _of(frame=frame, speeds=frame.speed)] == [("DataFrame", "2 × 2", "hour, speed", True), ("Series", "2", "float64", True)]


@pytest.mark.parametrize("text", ["", "no", "{}", '[{"name": "x"}]', "[1]", "[" * 100_000])
def test_an_answer_that_is_none_gives_nothing(text):
    assert read(text) == []


def test_only_a_name_is_written():
    with pytest.raises(ValueError):
        written("x; import os", pathlib.Path("a"))
    assert written_said("done the first 2 rows of 3") == "the first 2 rows of 3" and written_said("done ") == ""
    with pytest.raises(ValueError, match="TypeError: no"):
        written_said("error TypeError: no")


def test_a_value_that_is_no_table_says_so_in_plain_words(tmp_path):
    said = WRITER["write"]("rain", tmp_path / "a.csv")
    assert said == "error a str is no table" and not (tmp_path / "a.csv").exists()
    with pytest.raises(ValueError, match="^a str is no table$"):
        written_said(said)
    assert WRITER["write"]([1], tmp_path / "no" / "a.csv").startswith("error FileNotFoundError: ")


def test_a_real_kernel_says_what_it_has_and_writes_it(real, tmp_path):  # noqa: F811
    first, second = _cells("import os\nx = [1, 2]\ndef f(): pass", "x.append(3); print(_, __)")
    real.run(first)
    asked = real.session.ask(ALL)
    real.until(asked.done)
    assert read(asked.result()) == [Variable("x", "list", "2", "[1, 2]", True)]
    out = tmp_path / "out.csv"
    asked = [real.session.ask(written("x", out)), real.session.ask("1 / 0"), real.session.ask(ALL)]
    real.run(second)  # held until the questions are answered
    real.until(lambda: all(each.done() for each in asked))
    assert written_said(asked[0].result()) == "" and out.read_text().split() == ["value", "1", "2"]
    assert "ZeroDivisionError" in str(asked[1].exception())
    assert _text(second) == " \n" and second["execution_count"] == 2


def test_what_was_asked_of_a_kernel_that_ends_fails(real):  # noqa: F811
    (cell,) = _cells("x = 1")
    real.run(cell)
    asked = real.session.ask("__import__('time').sleep(60)")
    real.session.stop()
    assert "ended" in str(asked.exception(1))
    assert "no kernel" in str(real.session.ask(ALL).exception(1))
