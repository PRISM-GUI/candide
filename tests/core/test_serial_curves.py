import time

import pytest

from candide.core.serial_curves import KEPT, MOST_CURVES, Curves, numbers


@pytest.mark.parametrize("line, found", [
    ("temperature:21.3,humidity:40", {"temperature": 21.3, "humidity": 40.0}),
    ("temperature: 21.3 °C  humidity = 40 %", {"temperature": 21.3, "humidity": 40.0}),
    ("Soil moisture: 512", {"Soil moisture": 512.0}),
    ("t:21.3 hum:40", {"t": 21.3, "hum": 40.0}),
    ("512", {"value": 512.0}),
    ("-1.5\t2e3 .5", {"1": -1.5, "2": 2000.0, "3": 0.5}),
    ("1, 2; 3", {"1": 1.0, "2": 2.0, "3": 3.0}),
    ("t:nan,h:40", {"h": 40.0}),
    ("23.5 C", {"value": 23.5}),
])  # fmt: skip
def test_the_numbers_of_a_line(line, found):
    assert numbers(line) == found


@pytest.mark.parametrize("line", ["", "ready", "Connecting to 192.168.1.12", "I (312) wifi: started", "12:30:05", "0x1F", "3 blind mice", "1,2,three", "a:1,b", "nan"])
def test_a_line_of_words_has_none(line):
    assert numbers(line) == {}


def test_a_long_line_takes_no_time():
    start = time.monotonic()
    for line in ("a " * 5000, "1 " * 5000, "a:" * 5000, " " * 10_000, "a" * 10_000, "1" * 10_000):
        numbers(line)
    assert time.monotonic() - start < 1


def test_curves_follow_the_lines_that_have_numbers():
    curves = Curves()
    curves.add(["ure:3", "ready", "t:1,h:10", "t:2,h:20", "t:3"])
    assert curves.series() == [("t", [1, 2, 3], [1.0, 2.0, 3.0]), ("h", [1, 2], [10.0, 20.0])]
    curves.clear()
    assert curves.series() == []


def test_only_the_last_values_and_a_few_curves_are_kept():
    curves = Curves()
    curves.add([f"v:{i}" for i in range(KEPT + 10)] + [",".join(f"c{i}:1" for i in range(MOST_CURVES + 5))] * 2)
    series = curves.series()
    assert len(series) == MOST_CURVES and len(series[0][1]) <= KEPT and series[0][1][-1] == KEPT + 9
