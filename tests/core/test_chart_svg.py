"""A chart drawn as an SVG: where its marks are, and that no numbers or names break it."""

import re
import xml.etree.ElementTree as ET

import pytest

from candide.core.chart_pictures import ChartPicture
from candide.core.chart_svg import _labels, names_of, number, series_names
from candide.core.mermaid import parse
from candide.core.svg_text import steady

NS = "{http://www.w3.org/2000/svg}"


def chart(source):
    parsed = parse(source)
    assert parsed.errors == ()
    return parsed.chart


def drawn(source, light=False):
    return ET.fromstring(steady(ChartPicture(chart(source)).svg(light=light)))


def bars(root):
    """x, y, width, height of each."""
    marks = root.find(f"{NS}g")
    return [tuple(float(each.get(side)) for side in ("x", "y", "width", "height")) for each in marks.findall(f"{NS}rect")]


def texts(root):
    return [each.text for each in root.iter(f"{NS}text")]


def test_a_pies_bars_are_as_long_as_their_shares():
    root = drawn('pie showData title Pets\n"Cats" : 1\n"Dogs" : 4\n')
    dogs, cats = bars(root)
    assert dogs[2] == pytest.approx(4 * cats[2], abs=0.5) and dogs[1] < cats[1]
    assert {"Pets", "Dogs", "4 (80.0 %)", "1 (20.0 %)"} <= set(texts(root))
    assert "80.0 %" in texts(drawn('pie\n"Cats" : 1\n"Dogs" : 4\n'))


def test_bars_stand_on_zero_side_by_side_and_lines_go_through_their_middle():
    root = drawn("xychart\nx-axis [a, b]\nbar [10, -5]\nbar [20, 5]\nline [10, 10]\n")
    first, below, second, above = bars(root)
    zero = first[1] + first[3]
    assert below[1] == pytest.approx(zero, abs=0.2) and above[1] + above[3] == pytest.approx(zero, abs=0.2)
    assert second[3] == pytest.approx(2 * first[3], abs=0.5)
    assert first[0] + first[2] <= second[0]
    x, y = map(float, root.find(f"{NS}g").find(f"{NS}polyline").get("points").split()[0].split(","))
    assert first[0] + first[2] <= x + 1.1 and x <= second[0] + 1.1 and y == pytest.approx(first[1], abs=0.2)


def test_a_horizontal_chart_grows_to_the_right():
    longer, shorter = bars(drawn("xychart horizontal\nx-axis [a, b]\nbar [10, 5]\n"))
    assert longer[0] == shorter[0] and longer[2] == pytest.approx(2 * shorter[2], abs=0.5) and longer[1] < shorter[1]


def test_what_lies_outside_the_asked_range_is_cut():
    root = drawn("xychart\ny-axis 10 --> 20\nbar [15, 5, 1e14]\n")
    half, under, over = bars(root)
    top, height = (float(root.find(f"{NS}clipPath/{NS}rect").get(side)) for side in ("y", "height"))
    assert under[1] >= top + height - 5.2 and half[3] == pytest.approx((height - 10) / 2, abs=0.5) and over[1] < top


def test_numbers_and_places_read_well():
    assert [number(each) for each in (3, 1234567, 0.30000000000000004, -2.5, 2e13)] == ["3", "1,234,567", "0.3", "-2.5", "2e+13"]
    c = chart("xychart\nx-axis 0 --> 50\nline [" + ",".join(["1"] * 400) + "]")
    assert [name for _place, name in _labels(c)] == ["0", "10", "20", "30", "40", "50"]
    assert names_of(chart("xychart\nx-axis 0 --> 10\nline [1, 2, 3]")) == ["0", "5", "10"]
    assert [name for _place, name in _labels(chart("xychart\nbar [1, 2, 3]"))] == ["1", "2", "3"]
    assert series_names(chart("xychart\nbar [1]\nline [1]\nbar b [1]\nline [1]")) == ["Bar 1", "Line 1", "b", "Line 2"]


@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize(
    "source",
    [
        "xychart\nline [0]",
        "xychart horizontal\nx-axis 3 --> 4\nline [5]",
        "xychart\nbar [1e15, -1e15, 1e-300]",
        "xychart\nline [1000000000000000, 999999999999999.9]",
        "xychart\nx-axis 1 --> 1.00000001\ny-axis 0 --> 1e-99\nline [1, 2, 3]",
        "xychart horizontal\nbar [" + ",".join(["7"] * 1000) + "]",
        "xychart\nx-axis [" + ",".join(["m" * 300] * 1000) + "]\n" + ("bar [" + ",".join(["7"] * 1000) + "]\n") * 8,
        "pie\n" + "".join(f'"slice {at}" : {at}\n' for at in range(100)),
        'pie title <script> & "x" \x07\n"</text><image href=\'file:///etc/passwd\'/>" : 1\n"' + "w" * 500 + '" : 0\n',
    ],
)
def test_no_numbers_or_names_break_the_drawing(source, light):
    root = drawn(source, light)
    width, height = float(root.get("width")), float(root.get("height"))
    assert width == 900 and 60 < height < 3300
    assert {each.tag.removeprefix(NS) for each in root.iter()} <= {"svg", "rect", "clipPath", "g", "text", "polyline", "circle"}
    assert not re.search(r"\b(nan|inf)\b", ET.tostring(root, encoding="unicode"))
