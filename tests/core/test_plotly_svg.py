"""Figures as Plotly 6 and 7 write them in a notebook."""

import base64
import copy
import json
import random
import re
import struct
import time
import xml.etree.ElementTree as ET

import pytest

from candide.core.plotly_svg import about, drawn, not_drawn


def _packed(*values):
    return {"dtype": "f8", "bdata": base64.b64encode(struct.pack(f"<{len(values)}d", *values)).decode()}


def _drawn(*traces, **layout):
    svg = drawn(json.dumps({"data": traces, "layout": layout}))
    ET.fromstring(svg)
    return svg


def _texts(svg):
    return re.findall(r"<text[^>]*>([^<]*)</text>", svg)


def _boxes(svg):
    """Those that are bars."""
    group = svg.split('<g fill-opacity="1">')[1:]
    return [tuple(map(float, box)) for part in group for box in re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', part.partition("</g>")[0])]


def _line(svg, at=0):
    return [tuple(map(float, place.split(","))) for place in re.findall(r'<polyline points="([^"]*)" fill="none" stroke="#(?!dcdbd6)', svg)[at].split()]


def test_a_line_with_a_gap_its_title_and_its_axes():
    svg = _drawn(
        {"type": "scatter", "mode": "lines", "x": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"], "y": [1, None, 3, 2]},
        title={"text": "The <b>wind</b> &amp; us"}, xaxis={"title": {"text": "time"}}, yaxis={"title": "km/s"},
    )
    texts = _texts(svg)
    assert texts[0] == "The wind &amp; us" and {"time", "km/s", "1 Jan 2026", "3 Jan"} <= set(texts)
    assert len(_line(svg)) == 1 and len(_line(svg, 1)) == 2
    (x0, y0), (x1, y1) = _line(svg, 1)
    assert x1 > x0 and y1 > y0  # 2 is lower than 3


def test_packed_numbers_and_the_colour_of_each_trace():
    svg = _drawn({"y": _packed(1, 2, 4), "name": "a"}, {"y": _packed(4, 2, 1), "name": "b", "line": {"color": "red"}})
    assert svg.count("<circle") == 6 and 'stroke="#636efa"' in svg and 'stroke="red"' in svg
    assert {"a", "b"} <= set(_texts(svg))


def test_what_is_no_colour_is_not_written():
    svg = _drawn({"y": [1, 2], "line": {"color": 'red"/><script>'}, "name": "<img src=x>"}, showlegend=True)
    assert "script" not in svg and "img" not in svg


def test_bars_beside_and_on_top_of_each_other():
    one, two = {"type": "bar", "x": ["a", "b"], "y": [1, 2]}, {"type": "bar", "x": ["a", "b"], "y": [3, -1]}
    beside = _boxes(_drawn(one, two))
    assert beside[0][0] < beside[2][0] < beside[1][0]
    stacked = _boxes(_drawn(one, two, barmode="relative"))
    assert stacked[0][0] == stacked[2][0] and stacked[2][1] + stacked[2][3] == pytest.approx(stacked[0][1], abs=0.2)
    assert stacked[3][1] == pytest.approx(stacked[1][1] + stacked[1][3], abs=0.2)  # below nothing


def test_bars_that_lie():
    boxes = _boxes(_drawn({"type": "bar", "x": [1, 3], "y": ["a", "b"], "orientation": "h"}))
    assert boxes[1][2] == pytest.approx(3 * boxes[0][2] , abs=4) and boxes[0][1] > boxes[1][1]


def test_a_histogram_counts():
    boxes = _boxes(_drawn({"type": "histogram", "x": [1, 1.2, 1.4, 2.5, 3.5, 3.6], "xbins": {"start": 1, "size": 1}}))
    heights = [height for _x, _y, _w, height in boxes]
    assert heights[0] == pytest.approx(3 * heights[1], abs=0.5) and heights[2] == pytest.approx(2 * heights[1], abs=0.5)
    named = _boxes(_drawn({"type": "histogram", "x": ["a", "b", "a"]}))
    assert named[0][3] == pytest.approx(2 * named[1][3], abs=0.5)


def test_a_histogram_that_lies_counts_as_its_own_bins_say():
    values = list(range(100))
    few = _boxes(_drawn({"type": "histogram", "orientation": "h", "y": values, "nbinsx": 2}))
    many = _boxes(_drawn({"type": "histogram", "orientation": "h", "y": values, "nbinsx": 2, "nbinsy": 20}))
    assert len(many) > len(few)


def test_a_box_and_what_is_far_from_it():
    svg = _drawn({"type": "box", "y": [1, 2, 3, 4, 5, 50], "name": "speed"})
    assert svg.count("<circle") == 1 and "speed" in _texts(svg)


def test_a_table_of_numbers_with_its_colours():
    svg = _drawn({"type": "heatmap", "z": [[0, 1], [2, None]], "texttemplate": "%{z}", "colorbar": {"title": {"text": "nT"}}})
    assert "data:image/png;base64," in svg and "linearGradient" in svg
    assert {"0", "1", "2", "nT"} <= set(_texts(svg))


def test_a_colour_scale_of_a_name_short_hex_and_hsl_is_drawn_as_it_is():
    scale = [[0, "red"], [0.5, "#0f0"], [1, "hsl(240, 100%, 50%)"]]
    stops = set(re.findall(r'stop-color="[^"]*"', _drawn({"type": "heatmap", "z": [[0, 1], [2, 3]], "colorscale": scale})))
    assert {'stop-color="rgb(255,0,0)"', 'stop-color="rgb(0,255,0)"', 'stop-color="rgb(0,0,255)"'} <= stops


def test_a_line_below_where_a_bar_of_a_log_axis_starts_keeps_its_place():
    svg = _drawn({"y": [-1000, -500], "mode": "lines"})
    assert all(0 <= y <= 480 for _x, y in _line(svg))


def _painted(svg):
    """The size of the picture inside, in pixels, and where it is."""
    data = base64.b64decode(re.search(r'href="data:image/png;base64,([^"]*)"', svg)[1])
    place = re.search(r'<image x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="([\d.]+)"', svg)
    return struct.unpack(">II", data[16:24]), tuple(map(float, place.groups()))


def test_a_narrow_range_paints_no_more_than_the_page():
    table = {"type": "heatmap", "z": [[at + row for at in range(100)] for row in range(100)]}
    (whole, _), (narrow, (x, y, width, height)) = _painted(_drawn(table)), _painted(_drawn(table, xaxis={"range": [50, 50.5]}, yaxis={"range": [50, 50.5]}, height=2000))
    assert whole[0] * whole[1] < 1_000_000 and narrow[0] <= 900 and narrow[1] <= 2000
    assert narrow == (round(width), round(height)) and 0 <= x and 0 <= y


def test_a_picture_in_a_figure_and_one_that_is_too_large():
    said = lambda *size: {"type": "image", "source": "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", *size)).decode()}
    assert "<image" in _drawn(said(4, 2))
    with pytest.raises(ValueError, match="too many pixels"):
        _drawn(said(100_000, 100_000))


def test_powers_of_ten_and_a_range_that_is_asked():
    svg = _drawn({"x": [1, 1000], "y": [0, 5]}, xaxis={"type": "log"}, yaxis={"range": [0, 10]})
    assert {"1", "10", "100", "1000", "10"} <= set(_texts(svg))


def test_two_figures_in_one_and_a_second_scale():
    apart = _drawn({"y": [1, 2]}, {"y": [1, 2], "xaxis": "x2", "yaxis": "y2"}, xaxis={"domain": [0, 0.45]}, xaxis2={"domain": [0.55, 1], "anchor": "y2"}, yaxis2={"anchor": "x2"})
    assert _line(apart)[1][0] < _line(apart, 1)[0][0]
    over = _drawn({"y": [1, 2]}, {"y": [100, 200], "yaxis": "y2"}, yaxis2={"overlaying": "y", "side": "right"})
    assert _line(over) == _line(over, 1) and {"1", "100"} <= set(_texts(over))


def test_lines_across_and_notes():
    svg = _drawn(
        {"y": [0, 10]},
        shapes=[{"type": "line", "x0": 0.5, "x1": 0.5, "y0": 0, "y1": 1, "yref": "y domain", "line": {"dash": "dash"}}, {"x0": 0, "x1": 1, "y0": 2, "y1": 3, "fillcolor": "green", "opacity": 0.2}],
        annotations=[{"text": "shock", "x": 0.5, "y": 5}, {"text": "above", "xref": "paper", "yref": "paper", "x": 0, "y": 1, "showarrow": False}],
    )
    assert {"shock", "above"} <= set(_texts(svg)) and "stroke-dasharray" in svg and 'fill="green"' in svg


def test_error_bars():
    svg = _drawn({"x": [1, 2], "y": [5, 6], "mode": "markers", "error_y": {"type": "data", "array": [1, 2]}})
    first, second = (_line(svg, at) for at in (0, 1))
    assert second[0][1] - second[1][1] == pytest.approx(2 * (first[0][1] - first[1][1]), abs=0.3)


def test_a_pie_is_drawn_as_bars():
    assert {"b", "75.0 %"} <= set(_texts(_drawn({"type": "pie", "labels": ["a", "b"], "values": [1, 3]})))


def test_other_kinds_are_told():
    figure = {"data": [{"type": "surface", "z": [[1]]}, {"type": "bar"}, {"type": "mesh3d", "visible": False}], "layout": {"title": "A"}}
    assert not_drawn(figure) == ["surface"] and about(figure) == "Plotly figure; A; surface, bar"
    with pytest.raises(ValueError, match="surface"):
        drawn(json.dumps(figure))


def test_a_million_points_are_drawn_soon():
    count = 1_000_000
    values = base64.b64encode(struct.pack(f"<{count}f", *(at % 977 for at in range(count)))).decode()
    begun = time.process_time()
    svg = drawn(json.dumps({"data": [{"type": "scattergl", "mode": "lines", "y": {"dtype": "f4", "bdata": values}}]}))
    assert len(svg) < 200_000 and time.process_time() - begun < 10


_WHOLE = {
    "data": [
        {"type": "scatter", "mode": "lines+markers", "x": ["2026-01-01", "2026-01-02"], "y": [1, 2], "stackgroup": "1", "marker": {"size": [1, 2], "sizemode": "area", "sizeref": 0.1}},
        {"type": "bar", "x": [1, 2], "y": [3, 4], "xaxis": "x2", "yaxis": "y2", "marker": {"color": [1, 2], "coloraxis": "coloraxis"}},
        {"type": "histogram", "x": [1, 2, 2], "xaxis": "x3", "yaxis": "y3", "nbinsx": 4, "histnorm": "percent"},
        {"type": "box", "y": [1, 2, 9], "xaxis": "x4", "yaxis": "y4", "name": "b"},
        {"type": "heatmap", "z": [[1, 2], [3, 4]], "xaxis": "x5", "yaxis": "y5", "x": ["a", "b"]},
        {"type": "image", "source": "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 3, 2)).decode(), "xaxis": "x6", "yaxis": "y6"},
    ],
    "layout": {
        "title": {"text": "t"}, "height": 500, "width": 700, "barmode": "stack", "coloraxis": {"colorscale": [[0, "#000000"], [1, "rgb(1,2,3)"]], "cmin": 0, "cmax": 4},
        "xaxis": {"type": "date", "range": ["2026-01-01", "2026-01-03"], "domain": [0, 0.5]}, "yaxis2": {"type": "log", "overlaying": "y", "side": "right"}, "xaxis2": {"matches": "x3"},
        "xaxis3": {"tickvals": [1, 2], "ticktext": ["a", "b"], "title": {"text": "n"}},
        "shapes": [{"type": "rect", "x0": 0, "x1": 1, "y0": 0, "y1": 1, "xref": "paper", "yref": "paper"}], "annotations": [{"text": "n", "x": "2026-01-02", "y": 1, "ax": 3}],
    },
}


def test_a_damaged_figure_is_refused_or_drawn_and_nothing_else():
    """Another program, or somebody else, may have written it."""
    strange = [None, "", "x", "y9", -1, 0, 1e308, float("nan"), True, [], {}, [[]], [None], [1, 2, 3], {"a": 1}, {"dtype": "f8", "bdata": "AAA"}, "2026-01-01", "nan", 10**400, "\0", 1e-300]
    chance = random.Random(3)
    drawings = 0
    begun = time.process_time()
    for _round in range(3000):
        figure = copy.deepcopy(_WHOLE)
        for _change in range(chance.randint(1, 3)):
            owner = figure
            while True:
                key = chance.choice(list(owner)) if isinstance(owner, dict) else chance.randrange(len(owner))
                if not isinstance(owner[key], (dict, list)) or not owner[key] or chance.random() < 0.25:
                    break
                owner = owner[key]
            owner[key] = chance.choice(strange)
        try:
            ET.fromstring(drawn(json.dumps(figure)))
            drawings += 1
            about(figure)
        except ValueError:
            pass
    assert drawings > 1000 and time.process_time() - begun < 60
