from datetime import UTC, datetime

import pytest

from candide.core.axis_ticks import date_ticks, linear_ticks, log_ticks


def _at(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def test_round_numbers():
    assert linear_ticks(0, 1, 5) == [(0, "0"), (0.2, "0.2"), (0.4, "0.4"), (pytest.approx(0.6), "0.6"), (0.8, "0.8"), (1, "1")]
    assert [text for _place, text in linear_ticks(-2.5e6, 2.5e6, 4)] == ["-2,000,000", "0", "2,000,000"]


def test_powers_of_ten():
    assert log_ticks(-2, 3, 8) == [(-2, "0.01"), (-1, "0.1"), (0, "1"), (1, "10"), (2, "100"), (3, "1000")]
    assert [text for _place, text in log_ticks(-20, 20, 6)] == ["1e-14", "1e-07", "1", "1e+07", "1e+14"]
    assert [text for _place, text in log_ticks(0.1, 0.7, 5)] == ["2", "3", "4", "5"]


@pytest.mark.parametrize("ends, most, texts", [
    (("2026-01-01", "2026-01-02"), 5, ["1 Jan 2026", "06:00", "12:00", "18:00", "2 Jan"]),
    (("2026-01-01T06:00", "2026-01-01T06:02"), 4, ["06:00:00, 1 Jan 2026", "06:00:30", "06:01:00", "06:01:30", "06:02:00"]),
    (("2026-01-30", "2026-02-02"), 4, ["30 Jan 2026", "31 Jan", "1 Feb", "2 Feb"]),
    (("2025-11-15", "2026-04-15"), 6, ["Dec 2025", "2026", "Feb 2026", "Mar 2026", "Apr 2026"]),
    (("1950-01-01", "2026-01-01"), 5, ["Jan 1960", "1980", "2000", "2020"]),
])
def test_dates(ends, most, texts):
    assert [text for _place, text in date_ticks(*map(_at, ends), most)] == texts


def test_less_than_a_second():
    start = _at("2026-01-01T00:00:01")
    assert [text for _place, text in date_ticks(start, start + 0.004, 4)][1:3] == ["00:00:01.001", "00:00:01.002"]


def test_ticks_a_whole_second_apart_say_their_clock_and_the_first_its_day():
    start = _at("2026-01-01T00:00:00")
    assert [text for _place, text in date_ticks(start, start + 2.8, 4)] == ["1 Jan 2026", "00:00:01", "00:00:02"]
