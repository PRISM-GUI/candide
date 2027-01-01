from array import array

import pytest

from candide.core.vcd import Signal, Trace, Waves
from candide.core.waves_compare import compared
from candide.core.waves_draw import as_text, left_width
from candide.core.waves_plot import lines_of, next_gap, rows_moved, spaced
from candide.core.waves_view import Row, View


def _signal(name, changes, width=1, kind="bits", scope=("tb",)):
    times, values = zip(*changes) if changes else ((), ())
    return Signal(scope, name, width, kind, Trace(array("q", times), list(values)))


CLOCK = [(0, "0"), (5, "1"), (10, "0")]
BEFORE = Waves((_signal("clk", CLOCK), _signal("count", [(0, "0000"), (10, "0001"), (20, "0010")], 4)), -9, 40)
AFTER = Waves((_signal("clk", CLOCK), _signal("count", [(0, "0"), (10, "11"), (20, "10"), (30, "111")], 4), _signal("new", [(0, "1")])), -9, 40)


def test_only_what_differs_is_said_and_when():
    found = compared(AFTER, BEFORE)
    assert list(found.others) == ["tb.clk", "tb.count"]
    assert {path: list(times) for path, times in found.starts.items()} == {"tb.count": [10, 30]}
    assert found.apart("tb.count") == [(10, 20), (30, 40)]
    assert found.differing == ["tb.count"]


def test_the_first_to_differ_comes_first():
    def waves(late, early):
        return Waves((_signal("late", [(late, "1")]), _signal("early", [(early, "1")], scope=("tb", "dut"))), -9, 40)

    assert compared(waves(9, 2), waves(12, 3)).differing == ["tb.dut.early", "tb.late"]


def test_from_one_difference_to_the_next():
    found = compared(AFTER, BEFORE)
    assert found.next_start(["tb.clk", "tb.count"], -1) == (10, "tb.count")
    assert found.next_start(["tb.count"], 10) == (30, "tb.count")
    assert found.next_start(["tb.count"], 30) is None
    assert found.next_start(["tb.count"], 30, forward=False) == (10, "tb.count")
    assert found.next_start(["tb.clk"], -1) is None


@pytest.mark.parametrize(("exponent", "factor"), [(-12, 1000), (-15, 1_000_000)])
def test_another_unit_of_time_is_no_difference(exponent, factor):
    finer = Waves(tuple(_signal(s.name, [(t * factor, v) for t, v in zip(s.trace.times, s.trace.values)], s.width) for s in BEFORE.signals), exponent, 40 * factor)
    assert compared(BEFORE, finer).starts == {} and compared(finer, BEFORE).starts == {}
    assert compared(finer, BEFORE).others["tb.clk"].trace.times[1] == 5 * factor


def test_another_name_of_the_test_bench_is_the_same_design():
    renamed = Waves(tuple(Signal(("TOP",), s.name, s.width, s.kind, s.trace) for s in BEFORE.signals), -9, 40)
    assert list(compared(BEFORE, renamed).others) == ["tb.clk", "tb.count"]


def test_what_comes_after_the_end_of_the_shorter_one_is_no_difference():
    assert compared(AFTER, Waves(BEFORE.signals, -9, 9)).starts == {}


def test_a_name_twice_is_not_guessed():
    twice = Waves((_signal("clk", CLOCK, scope=("a",)), _signal("clk", CLOCK, scope=("b",))), -9, 40)
    assert compared(BEFORE, twice).others == {}


VIEW = View(tuple(map(Row, AFTER.signals)), 0.0, 1.0, cursor=12)


def test_a_signal_that_differs_has_the_other_one_below():
    text = as_text(AFTER, VIEW, left_width(VIEW.rows) + 41, compared(AFTER, BEFORE)).split("\n")
    assert len(text) == 6
    assert (text[2].split()[:2], text[3].split()[0]) == (["count", "3"], "1")
    assert text[2].split("│")[1:] == ["0        ", "3        ", "2        ", "7"]
    assert text[3].split("│")[1:] == ["0        ", "1        ", "2"]
    left = left_width(VIEW.rows)
    assert text[4][left:] == " " * 10 + "!" * 10 + " " * 10 + "!" * 11


def _lines(rows, beside=None):
    return lines_of(rows, beside, "the run before", lambda _row, signal: list(signal.trace.values))


def test_the_plot_has_a_line_for_each_signal_and_for_what_the_other_waves_have():
    lines = _lines(VIEW.rows, compared(AFTER, BEFORE))
    assert [(line.row, line.said["name"]) for line in lines] == [(0, "clk"), (1, "count"), (1, "  in the run before"), (2, "new")]
    assert lines[1].said["marks"] == [(10, 20), (30, 40)]
    assert (lines[1].said["radix"], lines[1].said["width"]) == ("hex", 4)
    assert "radix" not in lines[0].said


def test_signals_are_below_the_name_of_their_module():
    rows = tuple(Row(_signal(name, CLOCK, scope=scope)) for name, scope in (("clk", ("tb",)), ("a", ("tb", "dut")), ("b", ("tb", "dut")), ("c", ("tb", "dut", "fifo"))))
    lines = _lines(rows)
    assert [line.said["name"] for line in lines if line.row is None] == ["tb", "tb.dut", "tb.dut.fifo"]
    assert [line.row for line in lines] == [None, 0, None, 1, 2, None, 3]
    assert rows_moved(lines, 4, 1) == [2, 0, 1, 3]
    assert rows_moved(lines, 1, 6) == [1, 2, 3, 0]
    assert rows_moved(lines, 2, 0) == [1, 2, 0, 3]  # a module takes its signals with it
    assert rows_moved(lines, 2, 3) == [0, 1, 2, 3]  # onto itself
    assert rows_moved(lines, 0, 6) == [1, 2, 3, 0]


def test_a_curve_takes_some_height_and_a_word_is_none():
    level = Row(_signal("level", [(0, "1.5")], 64, "real"), curve=True, color="#112233")
    state = Row(_signal("state", [(0, "idle")], 8, "text"), curve=True)
    [first, second] = [line.said for line in _lines((level, state))]
    assert (first["curve"], first["rows"], first["color"]) == (True, 3, "#112233")
    assert "radix" not in first and "curve" not in second


def test_the_gaps_between_the_waves_go_from_the_least_to_the_most():
    assert [next_gap(now, True) for now in (2, 6, 7, 40)] == [6, 12, 12, None]
    assert [next_gap(now, False) for now in (2, 6, 7, 40)] == [None, 2, 6, 30]


def test_a_curve_keeps_its_height_whatever_the_gap():
    assert [spaced({"rows": tall}, gap)["rows"] for tall, gap in ((3, 2), (3, 20), (24, 20), (3, 40))] == [3, 2, 13, 1]
    assert spaced({"name": "clk"}, 20) == {"name": "clk"}
