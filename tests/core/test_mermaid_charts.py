"""Mermaid's pie and xychart, as agents write them."""

import time

import pytest

from candide.core.mermaid import Series, parse


def messages(source):
    return [(e.line, e.message) for e in parse(source).errors]


def test_a_pie_has_its_slices_the_largest_first():
    p = parse('pie showData title Pets "adopted"\n  %% by volunteers\n  "Cats" : 85.9\n  "Dogs" : 386;\n\n  "Rats, mice": 15\n')
    assert p.errors == () and p.kind == "pie" and p.boxes == p.arrows == ()
    assert p.chart.title == 'Pets "adopted"' and p.chart.shows_values and p.chart.horizontal
    assert p.chart.names == ("Dogs", "Cats", "Rats, mice")
    assert p.chart.series == (Series("bar", "", (386, 85.9, 15)),)


@pytest.mark.parametrize("header", ["pie\ntitle Lines\n", "pie title Lines\n", "pie\n  showData\n  title Lines\n", "---\nconfig: x\n---\npie title Lines\n"])
def test_a_pies_title_is_in_its_header_or_under_it(header):
    p = parse(header + '"a" : 1\n')
    assert p.errors == () and p.chart.title == "Lines" and p.chart.shows_values == ("showData" in header)


def test_a_mistake_in_a_pie_is_said_with_its_line():
    assert messages('pie\n"a" : 1\n"b" 3\n"c" : -2\n"d" : lots\n') == [
        (3, "cannot read this line: '\"b\" 3'"),
        (4, "a slice cannot be less than 0"),
        (5, "cannot read this line: '\"d\" : lots'"),
    ]
    assert messages("%% x\npie title Empty\n")[0][0] == 2
    assert messages('pie\n"a" : 0\n')[0][1].startswith("nothing to draw")


XY = """xychart-beta
    title "Sales Revenue"
    x-axis "Month of it" [jan, "feb, mar", Apr il]
    y-axis "Revenue (in $)" 4000 --> 11000
    bar "2025" [5000, 6e3, +7500.5]
    line [5000, .5, -3]
    line "Goal" [1, 2]
"""


def test_an_xychart_has_its_axes_bars_and_lines():
    p = parse(XY)
    assert p.errors == () and p.kind == "xychart"
    c = p.chart
    assert (c.title, c.x_title, c.y_title) == ("Sales Revenue", "Month of it", "Revenue (in $)")
    assert c.names == ("jan", "feb, mar", "Apr il") and c.y_range == (4000, 11000) and not c.horizontal
    assert c.series == (
        Series("bar", "2025", (5000, 6000, 7500.5)),
        Series("line", "", (5000, 0.5, -3)),
        Series("line", "Goal", (1, 2)),
    )


def test_an_xychart_with_little_said():
    c = parse("xychart horizontal\nx-axis Time -1 --> 2.5\ny-axis Size\nbar[1,2]\n").chart
    assert c.horizontal and c.x_range == (-1, 2.5) and c.names == () and (c.x_title, c.y_title) == ("Time", "Size")
    assert parse("xychart\nx-axis 0-->10\nline [1]").chart.x_range == (0, 10)


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("bar [1, two, 3]", "not a number: 'two'"),
        ("bar [1, , 3]", "cannot read the values: they go as in bar [3, 5, 2]"),
        ("line 1, 2", "cannot read the values: they go as in line [3, 5, 2]"),
        ('line "a [1, 2]', "a quote is never closed"),
        ("bar [1e99]", "not a number: '1e99'"),
        ("bar [nan]", "not a number: 'nan'"),
        ("y-axis 10 --> 0", "a range goes from a number up to another, as in 0 --> 10"),
        ("x-axis 1 --> 1.0000000000000002", "a range goes from a number up to another, as in 0 --> 10"),
        ("y-axis low --> high", "a range goes from a number up to another, as in 0 --> 10"),
        ("y-axis --> 3", "a range goes from a number up to another, as in 0 --> 10"),
        ("y-axis [a, b]", "an x-axis has names, as in x-axis [a, b]; a y-axis a range, as in y-axis 0 --> 10"),
        ("x-axis [a, b", "an x-axis has names, as in x-axis [a, b]; a y-axis a range, as in y-axis 0 --> 10"),
        ("bars [1]", "cannot read this line: 'bars [1]'"),
        ("line [1, 2, 3, 4]", "4 values for the 3 names of the x-axis"),
        ("bar [" + "1," * 1000 + "1]", "a bar has at most 1000 values"),
    ],
)
def test_a_mistake_in_an_xychart_is_said_with_its_line(line, said):
    assert messages(f"xychart-beta\nx-axis [a, b, c]\nbar [1]\n{line}\n") == [(4, said)]


def test_an_xychart_without_values_and_one_with_too_many_series():
    assert messages('xychart-beta\ntitle "x"\n') == [(1, "nothing to draw: a chart needs a line such as bar [3, 5, 2]")]
    assert messages("xychart-beta\n" + "bar [1]\n" * 9) == [(10, "a chart has at most 8 bars and lines")]


@pytest.mark.parametrize("line", ["bar " + "[" * 100_000, 'x-axis "' + " " * 100_000, "bar [" + "1 " * 100_000, "y-axis " + "-" * 100_000 + ">", '"' + "a" * 100_000 + '" ' + " " * 100_000])
@pytest.mark.parametrize("header", ["pie\n", "xychart\n"])
def test_a_line_made_to_be_slow_is_not(header, line):
    started = time.process_time()
    assert parse(header + line).errors
    assert time.process_time() - started < 2
