from concurrent.futures import Future

import pytest

from candide.core.debugger import EvalResult, Variable
from candide.dap import value_table


class Source:
    """A debugger that only lists."""

    values = {
        "speeds": EvalResult("size=3", "vector", 1),
        "long": EvalResult("Array(150)", "Array", 2),
        "runs": EvalResult("size=2", "vector", 3),
        "point": EvalResult("Point", "Point", 4),
        "one": EvalResult("42", "int", 0),
        "shapes": EvalResult("[]*main.Shape len: 2, cap: 2, [...]", "[]*main.Shape", 5, 2),
        "ages": EvalResult("map[int]int [...]", "map[int]int", 6, 3),
        "by_name": EvalResult("map[string]main.Shape [...]", "map[string]main.Shape", 7, 1),
        "raw": EvalResult("*[]uint8 len: 5000, cap: 5000, [...]", "*[]uint8", 8),
    }
    children = {
        1: [Variable("[0]", "1.5", "double", 0), Variable("[1]", "'a'", "char", 0), Variable("[raw]", "...", "", 9)],
        2: [Variable("[0…99]", "", "", 21), Variable("[100…149]", "", "", 22), Variable("length", "150", "", 0)],
        21: [Variable(str(n), str(n), "", 0) for n in range(100)],
        22: [Variable(str(n), str(n), "", 0) for n in range(100, 150)],
        3: [Variable("[0]", "{...}", "Run", 31), Variable("[1]", "{...}", "Run", 32)],
        31: [Variable("speed", "1", "", 0), Variable("[raw]", "", "", 0)],
        32: [Variable("speed", "2", "", 0), Variable("name", '"x"', "", 0)],
        5: [Variable("[0]", "*main.Shape {...}", "*main.Shape", 51), Variable("[1]", "*main.Shape nil", "*main.Shape", 0)],
        51: [Variable("", "main.Shape {...}", "main.Shape", 52)],
        52: [Variable("Name", '"a"', "string", 0), Variable("Sides", "4", "int", 0)],
        6: [Variable("len()", "3", "int", 0), Variable("27", "1", "int: int", 0), Variable("4", "2", "int: int", 0)],
        7: [Variable("len()", "1", "int", 0), Variable('"a"', "main.Shape {...}", "string: main.Shape", 52)],
        8: [Variable("", "[]uint8 ...", "[]uint8", 81, "", 5000)],
        81: [Variable("[0]", "97 = 0x61", "uint8", 0), Variable("[1]", "98 = 0x62", "uint8", 0)],
        4: [Variable("x", "1", "", 0), Variable("y", "2", "", 0)],
    }

    def evaluate(self, expression, frame_id, context):
        assert (frame_id, context) == (7, "watch")
        return _done(self.values[expression])

    def variables(self, ref, most=0):
        return _done(self.children[ref])


def _done(value):
    future = Future()
    future.set_result(value)
    return future


def _rows(expression, tmp_path):
    assert value_table.listed(Source(), expression, 7, tmp_path / "a.csv") == ""
    return (tmp_path / "a.csv").read_text().split()


def test_what_a_debugger_lists_makes_a_table(tmp_path):
    assert _rows("speeds", tmp_path) == ["value", "1.5", "a"]
    assert _rows("long", tmp_path) == ["value", *map(str, range(150))]
    assert _rows("runs", tmp_path) == ["speed,name", "1,", "2,x"]
    assert _rows("point", tmp_path) == ["name,value", "x,1", "y,2"]
    with pytest.raises(ValueError, match="one is one value: 42"):
        value_table.listed(Source(), "one", 7, tmp_path / "a.csv")


def test_what_delve_lists_makes_a_table(tmp_path):
    def said(expression):
        cut = value_table.listed(Source(), expression, 7, tmp_path / "a.csv")
        return cut, (tmp_path / "a.csv").read_text().splitlines()

    assert said("shapes") == ("", ["Name,Sides", "a,4", ","])  # what each pointer leads to
    assert said("ages") == ("the first 2 of 3", ["key,value", "27,1", "4,2"])  # its keys are no positions
    assert said("by_name") == ("", ["key,Name,Sides", "a,a,4"])
    assert said("raw") == ("the first 2 values", ["value", "97", "98"])


def test_what_a_helper_answers():
    assert value_table.answer("'done the first 2 rows of 3'") == "the first 2 rows of 3"
    assert value_table.answer("done \n") == ""
    with pytest.raises(ValueError, match="^TypeError: no$"):
        value_table.answer("'error TypeError: no'")
    with pytest.raises(value_table.NoHelper):
        value_table.answer("error: there is no embedded script interpreter")


def test_the_consoles_are_told_what_to_run(tmp_path):
    assert value_table.command("gdb", "a[1]", tmp_path).startswith("python import runpy; runpy.run_path(")
    assert value_table.command("lldb", "a[1]", tmp_path).startswith("`script import runpy; ")
    assert "(('a' + b), " in value_table.command("python", "'a' + b", tmp_path)
