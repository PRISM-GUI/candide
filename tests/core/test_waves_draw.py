from array import array

import pytest

from candide.core.vcd import Signal, Trace, Waves
from candide.core.waves_draw import as_text, drawn, left_width, names_of
from candide.core.waves_view import (
    Row, View, at_change, at_time, fitted, moved, next_radix, pointed, scrolled, selected, time_text, value_text, zoomed,
)


def _signal(name, changes, width=1, kind="bits", scope=("tb",)):
    times, values = zip(*changes)
    return Signal(scope, name, width, kind, Trace(array("q", times), list(values)))


CLOCK = _signal("clk", [(time, "01"[(time // 5) % 2]) for time in range(0, 40, 5)])
COUNT = _signal("count", [(0, "uuuuuuuu"), (5, "0"), (15, "11111"), (25, "100000")], 8, scope=("tb", "dut"))
STATE = _signal("state", [(0, "idle"), (15, "counting")], 8, "text")
WAVES = Waves((CLOCK, COUNT, STATE), -9, 40)
VIEW = View(tuple(map(Row, WAVES.signals)), 0.0, 1.0)


def _lines(view, columns=40):
    left = left_width(view.rows)
    return [line[left:] for line in as_text(WAVES, view, left + columns).split("\n")]


def test_a_bit_is_high_or_low_and_a_bus_says_its_value():
    _ruler, clock, count, state = _lines(VIEW)
    assert clock == ("▁" * 5 + "▇" * 5) * 4
    assert count == "│uu  │00       │1F       │20".ljust(len(count))
    assert state.split() == ["│idle", "│counting"]
    assert state.index("│counting") == 15


def test_the_times_are_round_numbers_where_they_are():
    ruler = _lines(VIEW)[0]
    assert [ruler.index(f"│{time}") for time in ("0 ns", "20 ns")] == [0, 20]


def test_a_time_that_does_not_fit_is_left_out():
    assert _lines(VIEW, 23)[0] == "│0 ns".ljust(20) + "│"


def test_several_changes_in_a_column_are_drawn_as_one_mark():
    _ruler, clock, count, _state = _lines(fitted(VIEW, WAVES, 5), 5)
    assert clock[:4] == "▒▒▒▒"
    assert "▒" in count


def test_nothing_is_drawn_after_the_end():
    _ruler, clock, count, _state = _lines(VIEW, 60)
    assert (len(clock), len(count.rstrip())) == (41, 28)


def test_a_narrow_value_is_cut_and_says_so():
    count = _lines(View((Row(COUNT, "bin"),), 0.0, 2.0), 20)[1]
    assert count.rstrip() == "│…│000…│000…│001000…"


@pytest.mark.parametrize(("radix", "said"), [("hex", "F1"), ("dec", "241"), ("signed", "-15"), ("bin", "11110001")])
def test_a_bus_in_each_notation(radix, said):
    assert value_text("11110001", COUNT, radix) == said


def test_short_and_unknown_values_are_filled_on_the_left():
    assert value_text("1", COUNT, "bin") == "00000001"
    assert value_text("1", COUNT, "hex") == "01"
    assert value_text("1", COUNT, "signed") == "1"
    assert value_text("x", COUNT, "hex") == "xx"
    assert value_text("x1010", COUNT, "dec") == "xA"
    assert value_text("z", COUNT, "bin") == "zzzzzzzz"
    assert value_text(None, COUNT, "hex") == ""


@pytest.mark.parametrize(("time", "exponent", "said"), [
    (0, -15, "0 ns"), (70_000_000, -15, "70 ns"), (12_500, -12, "12.5 ns"), (5, -9, "5 ns"), (1_000_000, -9, "1 ms"),
    (15, -8, "150 ns"), (3, 0, "3 s"), (999, -15, "999 fs"),
])
def test_a_time_is_said_in_a_readable_unit(time, exponent, said):
    assert time_text(time, exponent) == said


def test_names_leave_out_the_modules_they_share():
    assert names_of(VIEW.rows) == ["clk", "dut.count", "state"]


def test_the_values_and_the_time_at_the_cursor_show_on_the_left():
    text = as_text(WAVES, at_time(VIEW, WAVES, 40, 17), 80).split("\n")
    assert text[0].startswith("17 ns")
    assert text[1].split()[1] == "1"
    assert text[2].split()[1] == "1F"
    assert text[3].split()[1] == "counting"


def test_the_time_between_two_places_is_said():
    view = View(VIEW.rows, 0.0, 1.0, cursor=35, marker=10)
    assert "Δ 25 ns" in as_text(WAVES, view, 80).split("\n")[0]


def test_zooming_keeps_the_time_under_the_pointer():
    near = zoomed(VIEW, WAVES, 40, 4, 20)
    assert near.scale == 0.25
    assert near.time_at(20) == 20
    assert zoomed(near, WAVES, 40, 1000, 20).scale >= 0.01
    assert zoomed(near, WAVES, 40, 0.0001, 20) == fitted(near, WAVES, 40)


def test_moving_stays_on_the_waves():
    near = zoomed(VIEW, WAVES, 40, 4, 0)
    assert moved(near, WAVES, 40, 8).start == 2
    assert moved(near, WAVES, 40, -100).start == 0
    assert moved(near, WAVES, 40, 10_000).start < WAVES.end


def test_a_click_beside_a_change_takes_the_change():
    wide = View(VIEW.rows, 0.0, 10.0)
    assert pointed(wide, WAVES, 1, 1).cursor == 15
    assert pointed(wide, WAVES, 1, None).cursor == 10


def test_from_change_to_change_of_the_selected_row():
    view = selected(VIEW, 1, 10)
    there = [view := at_change(view, WAVES, 40, True) for _ in range(5)]
    assert [each.cursor for each in there] == [0, 5, 15, 25, 25]
    assert at_change(there[-1], WAVES, 40, False).cursor == 15
    assert at_change(View(), WAVES, 40, True) == View()


def test_a_change_out_of_sight_is_brought_in_sight():
    near = zoomed(selected(VIEW, 1, 10), WAVES, 40, 10, 0)
    there = at_time(near, WAVES, 40, 25)
    assert 0 <= there.column_of(25) < 40


def test_rows_scroll_and_the_selected_one_stays_in_sight():
    assert scrolled(VIEW, 5, 2).top == 1
    assert scrolled(VIEW, -5, 2).top == 0
    assert selected(VIEW, 9, 2) == View(VIEW.rows, 0.0, 1.0, selected=2, top=1)
    assert next_radix(VIEW, 1).rows[1].radix == "dec"


def test_every_line_has_the_width_asked_for():
    from candide.core.ansi import strip_ansi

    for columns in (1, 20, 41, 100):
        width = max(columns, left_width(VIEW.rows) + 1)
        assert {len(strip_ansi(line)) for line in drawn(WAVES, VIEW, columns, 4)} == {width}


def test_only_the_lines_there_is_room_for():
    assert len(drawn(WAVES, VIEW, 80, 3)) == 3
    assert len(drawn(WAVES, View(), 80, 3)) == 1
