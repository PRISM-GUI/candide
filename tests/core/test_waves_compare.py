from array import array

import pytest

from candide.core.vcd import Signal, Trace, Waves
from candide.core.waves_compare import compared
from candide.core.waves_draw import as_text, drawn, left_width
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


def test_each_signal_has_the_other_one_below():
    text = as_text(AFTER, VIEW, left_width(VIEW.rows) + 41, compared(AFTER, BEFORE)).split("\n")
    assert len(text) == 7
    assert (text[3].split()[:2], text[4].split()[0]) == (["count", "3"], "1")
    assert text[3].split("│")[1:] == ["0        ", "3        ", "2        ", "7"]
    assert text[4].split("│")[1:] == ["0        ", "1        ", "2"]
    assert text[6] == ""  # the other waves have no such signal


def test_what_differs_stands_out():
    below = drawn(AFTER, VIEW, left_width(VIEW.rows) + 41, 20, compared(AFTER, BEFORE))[4]
    assert "\x1b[0;31m│1" in below and "\x1b[0;2m1           │0        \x1b" in below


def test_two_lines_a_signal_leave_room_for_half_of_them():
    assert len(drawn(AFTER, VIEW, 80, 5, compared(AFTER, BEFORE))) == 5
    assert len(drawn(AFTER, VIEW, 80, 4, compared(AFTER, BEFORE))) == 3
