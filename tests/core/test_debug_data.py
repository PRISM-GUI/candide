import collections
import csv
import dataclasses

import pytest

from candide.debug_helper import python_value
from candide.debug_helper.python_value import write


def _rows(value, tmp_path):
    said = write(value, str(tmp_path / "a.csv"))
    assert said.startswith("done"), said
    with (tmp_path / "a.csv").open(newline="") as file:
        return list(csv.reader(file))


@dataclasses.dataclass
class Run:
    name: str
    speed: float


@pytest.mark.parametrize(
    "value, rows",
    [
        ([1, 2.5, None], [["value"], ["1"], ["2.5"], [""]]),
        ({"a": [1, 2], "b": (3, 4)}, [["a", "b"], ["1", "3"], ["2", "4"]]),
        ({"a": 1, "b": "x"}, [["key", "value"], ["a", "1"], ["b", "x"]]),
        ({"a": [1, 2], "b": [3]}, [["key", "value"], ["a", "[1, 2]"], ["b", "[3]"]]),
        ({"x": {"n": 1}, "y": {"n": 2}}, [["key", "n"], ["x", "1"], ["y", "2"]]),
        ([{"n": 1}, {"n": 2, "m": 3}], [["n", "m"], ["1", ""], ["2", "3"]]),
        ([(1, 2), (3,)], [["column 0", "column 1"], ["1", "2"], ["3", ""]]),
        ([collections.namedtuple("P", "x y")(1, 2)], [["x", "y"], ["1", "2"]]),
        ([Run("a", 1.5)], [["name", "speed"], ["a", "1.5"]]),
        ({3}, [["value"], ["3"]]),
        ([], [["value"]]),
    ],
)
def test_what_python_has(value, rows, tmp_path):
    assert _rows(value, tmp_path) == rows


@pytest.mark.parametrize("value, why", [("text", "a str is no table"), (3, "an int is no table"), (iter([1]), "iterator"), (Run("a", 1), "a Run is no table")])
def test_what_is_no_table_says_why(value, why, tmp_path):
    said = write(value, str(tmp_path / "a.csv"))
    assert said.startswith("error") and why in said


def test_arrays(tmp_path):
    numpy = pytest.importorskip("numpy")
    assert _rows(numpy.arange(3) / 2, tmp_path) == [["value"], ["0.0"], ["0.5"], ["1.0"]]
    assert _rows(numpy.arange(4).reshape(2, 2), tmp_path) == [["column 0", "column 1"], ["0", "1"], ["2", "3"]]
    assert _rows(numpy.array([1 + 2j]), tmp_path) == [["real", "imaginary"], ["1.0", "2.0"]]
    assert _rows(numpy.array(["2025-01-01T00:00"], "datetime64[m]"), tmp_path)[1] == ["2025-01-01T00:00"]
    assert _rows(numpy.array([(1, 2.5)], [("n", int), ("v", float)]), tmp_path) == [["n", "v"], ["1", "2.5"]]
    assert _rows(numpy.ma.array([1, 2], mask=[True, False]), tmp_path) == [["value"], [""], ["2"]]
    assert _rows({"t": numpy.arange(2), "v": [5, 6]}, tmp_path) == [["t", "v"], ["0", "5"], ["1", "6"]]
    assert "look at a part" in write(numpy.zeros((2, 2, 2)), str(tmp_path / "b.csv"))
    assert "one value" in write(numpy.float64(3), str(tmp_path / "b.csv"))


def test_the_rest_of_a_long_one_is_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(python_value, "MOST_ROWS", 2)
    assert write([1, 2, 3], str(tmp_path / "a.csv")) == "done the first 2 rows of 3"


def test_data_frames(tmp_path):
    pandas = pytest.importorskip("pandas")
    frame = pandas.DataFrame({"a": [1, 2]}, index=["x", "y"])
    assert _rows(frame, tmp_path) == [["", "a"], ["x", "1"], ["y", "2"]]
    assert _rows(frame.reset_index(drop=True)["a"], tmp_path) == [["a"], ["1"], ["2"]]
