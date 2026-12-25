"""Mermaid's gantt, journey, quadrantChart, gitGraph, kanban, packet, sankey and block: what is read, what is said of a mistake, and the drawing."""

import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import pytest

from candide.core import gantt_svg
from candide.core.chart_pictures import ChartPicture, count_of, summary_of, table_of
from candide.core.mermaid import parse
from candide.core.mermaid.settings import pairs
from candide.core.mermaid.model import Bits, Card, CellLink, Flow, JourneyStep, Point
from candide.core.mermaid.moments import written
from candide.core.svg_text import steady

NS = "{http://www.w3.org/2000/svg}"

GANTT = """gantt
    title A plan
    dateFormat YYYY-MM-DD
    axisFormat %d/%m
    excludes weekends
    section Design
    Talk, draw :done, crit, talk, 2026-01-05, 3d
    Write style :active, after talk, 2d
    Read it again: 1w
    section Build
    Release :milestone, rel, 2026-02-02, 0d
    Prepare :prep, 2026-01-12, until rel
"""
JOURNEY = """journey
    title My day
    section Go to work
      Make tea: 5: Me
      Go upstairs: 3: Me, Cat
    section Work
      Sit: 0
"""
QUADRANTS = """quadrantChart
    title Reach
    x-axis Low Reach --> High Reach
    y-axis Cheap
    quadrant-1 We should expand
    quadrant-3 Leave it
    Campaign A: [0.3, 0.6]
    Campaign: B:::big: [0.45, 1] radius: 12, color: #ff3300
    classDef big color: #109060
"""
GIT = """gitGraph LR:
    commit id: "one" tag: "v1"
    commit
    branch develop
    checkout develop
    commit id:"two" type: HIGHLIGHT msg: "a message"
    checkout main
    commit type: REVERSE
    merge develop id: "joined" tag: "v2"
    switch develop
    cherry-pick id: "joined"
"""
KANBAN = """kanban
  Todo
    [Create Documentation]
    docs[Write "the" page]@{ ticket: MC-2, assigned: 'knsv', priority: 'High' }
  id7[In progress]
"""
PACKET = """packet-beta
title UDP
0-15: "Source port"
+16: "Destination port"
32-95: "Data"
96: "End"
"""
SANKEY = '''sankey-beta
%% source,target,value
Coal,Electricity,30
Gas,Electricity,20.5
Gas, "Heat, ""warm""", 25
Electricity,Homes,0
'''
BLOCKS = """block-beta
  columns 3
  front["The front"] go<["asks"]>(right, down) back("Back end")
  space:2 pick{"Fresh?"}
  block:data["Where data is"]:2
    columns 2
    db[("Database")] log:5
  end
  disk((Disk)):::big
  front -- "logs" --> log
  db -.-> disk ==> data
  pick <--> disk
  style disk fill:#f00
"""
ALL = [GANTT, JOURNEY, QUADRANTS, GIT, KANBAN, PACKET, SANKEY, BLOCKS]


def chart(source):
    parsed = parse(source)
    assert parsed.errors == ()
    return parsed.chart


def messages(source):
    return [(e.line, e.message) for e in parse(source).errors]


def drawn(source, light=False):
    return ET.fromstring(steady(ChartPicture(chart(source)).svg(light=light)))


def texts(root):
    return [each.text for each in root.iter(f"{NS}text")]


def day(month, day, hour=0, minute=0):
    return datetime(2026, month, day, hour, minute)


def test_a_gantts_tasks_have_their_dates_without_the_days_off():
    c = chart(GANTT)
    assert (c.title, c.dated) == ("A plan", True)
    assert [(t.name, t.section, t.start, t.end) for t in c.tasks] == [
        ("Talk, draw", "Design", day(1, 5), day(1, 8)),
        ("Write style", "Design", day(1, 8), day(1, 10)),
        ("Read it again", "Design", day(1, 10), day(1, 21)),
        ("Release", "Build", day(2, 2), day(2, 2)),
        ("Prepare", "Build", day(1, 12), day(2, 2)),
    ]
    assert [(t.state, t.critical, t.milestone) for t in c.tasks[:4]] == [
        ("done", True, False), ("active", False, False), ("planned", False, False), ("planned", False, True),
    ]
    assert table_of(c)[1] == ["Talk, draw", "2026-01-05", "2026-01-08", "done, critical", "Design"]
    assert summary_of(c) == "Gantt of 5 tasks" and count_of(c) == 5


@pytest.mark.parametrize(
    ("form", "date", "length", "ends"),
    [
        ("HH:mm", "17:49", "2m", datetime(2000, 1, 1, 17, 51)),
        ("DD/MM/YYYY HH:mm", "31/01/2026 08:00", "1M", day(2, 28, 8)),
        ("MMM D, YYYY", "Feb 3 2026", "1.5h", None),
        ("D MMMM YYYY", "3 february 2026", "1.5h", day(2, 3, 1, 30)),
        ("X", "1767225600", "1d", day(1, 2)),
        ("YYYY-MM-DDTHH:mm:ss.SSS", "2026-01-01T10:00:00.250", "750ms", datetime(2026, 1, 1, 10, 0, 1)),
        ("YYYY-MM-DD", "2026-01-01", "1y", datetime(2027, 1, 1)),
        ("YYYY-MM-DD", "2026-01-01", "2026-01-04", day(1, 4)),
    ],
)
def test_a_gantts_dates_and_lengths(form, date, length, ends):
    p = parse(f"gantt\ndateFormat {form}\nA :{date}, {length}\n")
    assert (p.chart.tasks[0].end == ends and not p.errors) if ends else p.errors


def test_a_gantts_task_may_follow_one_written_further_down_and_ends_with_its_last_day():
    c = chart("gantt\ninclusiveEndDates\nA :after b c, 1d\nB :b, 2026-01-01, 2026-01-03\nC :c, 2026-01-02, 1d\n")
    assert [(t.start, t.end) for t in c.tasks][:2] == [(day(1, 4), day(1, 5)), (day(1, 1), day(1, 4))]


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("what is this", "cannot read this line: 'what is this'"),
        ("B :after gone, 1d", "no task has the id 'gone'"),
        ("B :b, after b, 1d", "this task waits for one that waits for it"),
        ("B :2026-02-31, 1d", "'2026-02-31' is neither a date as YYYY-MM-DD says, nor \"after\" the id of a task"),
        ("B :2026-02-01, 2026-01-01", "this task ends before it starts"),
        ("B :soon", "'soon' is neither a length such as 3d, nor a date as YYYY-MM-DD says"),
        ("B :99999999y", "'99999999y' is neither"),
        ("B :999999999d", "'999999999d' is neither"),
        ("dateFormat Qo", "cannot read dates written as 'Qo'; one that is read: YYYY-MM-DD HH:mm"),
        ("excludes xmas", "cannot leave out 'xmas': weekends, the name of a day, or a date as YYYY-MM-DD says"),
        ("excludes monday tuesday wednesday thursday friday weekends", None),
    ],
)
def test_a_mistake_in_a_gantt_is_said_with_its_line(line, said):
    found = messages(f"gantt\nA :a, 2026-01-05, 1d\n{line}\n")
    if said is None:
        assert found == [(2, "this task lasts too long, or no day is left to work on")]
    elif said.endswith("is neither"):
        assert found == [(3, "this task lasts too long")]
    else:
        assert found == [(3, said)]


def test_a_journey_has_its_steps():
    c = chart(JOURNEY)
    assert c.steps == (
        JourneyStep("Make tea", "Go to work", 5, ("Me",)),
        JourneyStep("Go upstairs", "Go to work", 3, ("Me", "Cat")),
        JourneyStep("Sit", "Work", 0, ()),
    )
    assert table_of(c)[2] == ["Go upstairs", "3 of 5", "Me, Cat", "Go to work"]
    assert messages("journey\nMake tea: 9: Me\n")[0][0] == 2 and messages("journey\n")[0][1].startswith("nothing to draw")


def test_a_quadrant_chart_has_its_names_and_points():
    c = chart(QUADRANTS)
    assert (c.title, c.x_ends, c.y_ends) == ("Reach", ("Low Reach", "High Reach"), ("Cheap", ""))
    assert c.names == ("We should expand", "", "Leave it", "")
    assert c.points == (Point("Campaign A", 0.3, 0.6), Point("Campaign: B", 0.45, 1))
    assert table_of(c)[0] == ["", "Low Reach to High Reach", "Cheap", "Quadrant"]
    assert messages("quadrantChart\nA: [0.3, 1.2]\nB [1]\n") == [
        (2, "a point lies between 0 and 1 on both axes, as in A: [0.3, 0.6]"),
        (3, "cannot read this line: 'B [1]'; a point goes as in A: [0.3, 0.6]"),
    ]


def test_a_git_graph_has_its_commits_and_their_parents():
    c = chart(GIT)
    assert c.branches == ("main", "develop")
    assert [(x.branch, x.parents, x.id, x.kind) for x in c.commits] == [
        ("main", (), "one", "commit"),
        ("main", (0,), "", "commit"),
        ("develop", (1,), "two", "highlight"),
        ("main", (1,), "", "reverse"),
        ("main", (3, 2), "joined", "merge"),
        ("develop", (2,), "", "cherry-pick"),
    ]
    assert c.commits[0].tags == ("v1",) and c.commits[2].message == "a message"
    assert table_of(c)[5] == ["joined", "main", "merge of develop", "v2"]
    assert table_of(c)[6][2] == "cherry-picked: joined from main"


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ("checkout gone", "no branch is called 'gone' yet: branch gone"),
        ("branch main", "there is a branch 'main' already"),
        ("merge main", "'main' has nothing to merge in 'main'"),
        ("cherry-pick id: \"x\"", "no commit has the id 'x'"),
        ("commit id: \"a\"", "there is a commit 'a' already"),
        ("commit type: BIG", "a commit's type is NORMAL, HIGHLIGHT or REVERSE"),
        ("commit id: \"b", "cannot read this line: 'commit id: \"b'"),
        ("rebase main", "cannot read this line: 'rebase main'"),
    ],
)
def test_a_mistake_in_a_git_graph_is_said_with_its_line(line, said):
    assert messages(f'gitGraph\ncommit id: "a"\n{line}\n') == [(3, said)]


def test_a_kanban_has_its_columns_and_cards():
    c = chart(KANBAN)
    assert [(column.title, column.cards) for column in c.columns] == [
        ("Todo", (Card("Create Documentation"), Card('Write "the" page', ("MC-2", "knsv", "High")))),
        ("In progress", ()),
    ]
    assert table_of(c)[2] == ['Write "the" page', "Todo", "MC-2, knsv, High"]


def test_a_packet_has_its_fields():
    c = chart(PACKET)
    assert c.fields == (Bits("Source port", 0, 15), Bits("Destination port", 16, 31), Bits("Data", 32, 95), Bits("End", 96, 96))
    assert messages('packet\n0-7: "a"\n9-10: "b"\n') == [(3, "this field starts at bit 9, and the one before it ends at 7")]
    assert messages('packet\n0-9999: "a"\n') == [(2, "a packet has at most 2048 bits")]
    assert messages('packet\n+0: "a"\n') == [(2, "a field has at least one bit")]


def test_a_sankey_has_its_flows():
    c = chart(SANKEY)
    assert c.flows == (
        Flow("Coal", "Electricity", 30), Flow("Gas", "Electricity", 20.5), Flow("Gas", 'Heat, "warm"', 25), Flow("Electricity", "Homes", 0),
    )  # fmt: skip
    assert summary_of(c) == "Sankey of 4 flows between 5 names" and table_of(c)[2] == ["Gas", "Electricity", "20.5"]
    assert {"Coal 30", "Gas 45.5", "Electricity 50.5"} <= set(texts(drawn(SANKEY)))


def test_the_bars_of_a_sankey_are_as_tall_as_what_goes_through_them():
    bars = {round(float(each.get("x"))): float(each.get("height")) for each in drawn("sankey\na,b,10\nb,c,5\nb,d,5\n").iter(f"{NS}rect")}
    a, b, last = [height for x, height in sorted(bars.items()) if x]
    assert a == b == pytest.approx(2 * last, abs=0.2)


def _sankey(*settings, flows="a,b,10\nb,c,4\nd,c,1\nb,e,6\n"):
    return f"---\nconfig:\n  sankey:\n{''.join(f'    {each}{chr(10)}' for each in settings)}---\nsankey-beta\n{flows}"


@pytest.mark.parametrize(("alignment", "columns"), [
    ("justify", [["a", "d"], ["b"], ["c", "e"]]), ("left", [["a", "d"], ["b"], ["c", "e"]]), ("right", [["a"], ["b", "d"], ["c", "e"]]),
    ("center", [["a"], ["b", "d"], ["c", "e"]]),
])  # fmt: skip
def test_the_names_of_a_sankey_are_aligned_as_asked(alignment, columns):
    root = drawn(_sankey(f"nodeAlignment: '{alignment}'", "showValues: false"))
    bars = [float(each.get("x")) for each in root.iter(f"{NS}rect")][1:]
    held = {}
    for name, x in zip(["a", "b", "c", "d", "e"], [x for _, x in sorted(zip(texts(root), bars))]):
        held.setdefault(x, []).append(name)
    assert [sorted(held[x]) for x in sorted(held)] == columns


def test_what_nothing_leaves_stays_near_when_a_sankey_is_aligned_to_the_left():
    flows = "a,b,1\nb,c,1\na,d,1\n"
    xs = {way: {t.text: t.get("x") for t in drawn(_sankey(f"nodeAlignment: {way}", "showValues: false", flows=flows)).iter(f"{NS}text")} for way in ("left", "justify")}
    assert xs["left"]["d"] == xs["left"]["b"] and xs["justify"]["d"] == xs["justify"]["c"]


def _bands_colours(source):
    return [each.get("fill") for each in drawn(source).iter(f"{NS}polygon")]


def test_the_flows_of_a_sankey_have_the_colours_asked():
    a, b = _bands_colours(_sankey())[0], _bands_colours(_sankey())[1]
    assert _bands_colours(_sankey("linkColor: target"))[0] == b != a and set(_bands_colours(_sankey('linkColor: "#a1a1a1"'))) == {"#a1a1a1"}
    gradient = drawn(_sankey("linkColor: gradient"))
    assert [stop.get("stop-color") for stop in next(gradient.iter(f"{NS}linearGradient"))] == [a, b]
    assert _bands_colours(_sankey("linkColor: gradient"))[0] == "url(#flow0)"
    assert _bands_colours(_sankey('linkColor: "url(http://x)"')) == _bands_colours(_sankey())
    asked = _sankey("nodeColors:", '  a: "#123456"', "  'b': '#abc'", '  c: "url(x)"', "showValues: true")
    assert _bands_colours(asked)[:2] == ["#123456", "#abc"] and "a 10" in texts(drawn(asked))
    assert _bands_colours("%%{init: {'sankey': {'nodeColors': {'a': '#123456', 'b': '#abc'}, 'linkColor': 'target'}}}%%\nsankey\na,b,1\n") == ["#abc"]


def test_the_values_of_a_sankey_are_written_as_asked():
    asked = _sankey("prefix: '$'", "suffix: ' M'")
    assert "a $10 M" in texts(drawn(asked)) and table_of(chart(asked))[1] == ["a", "b", "$10 M"]
    assert "a" in texts(drawn(_sankey("showValues: false")))


@pytest.mark.parametrize(("line", "said"), [
    ("a,b", "cannot read this line: 'a,b'; a flow goes as in Coal,Heat,12.5"), ("a,b,c", "cannot read this line: 'a,b,c'; a flow goes as in Coal,Heat,12.5"),
    ("a,,1", "a flow goes from a name to another one"), ("a,b,-1", "a flow is a number from 0 to 1e+15"), ("a,b,nan", "a flow is a number from 0 to 1e+15"),
])  # fmt: skip
def test_a_mistake_in_a_sankey_is_said_with_its_line(line, said):
    assert messages(f"sankey\nx,y,1\n{line}\n") == [(3, said)]
    assert messages("sankey\na,b,1\nb,c,1\nc,a,1\n")[0][1].startswith("a sankey does not flow in a circle: ")
    assert messages("sankey\n") == [(1, "nothing to draw: a sankey needs flows such as Coal,Heat,12.5")]


def test_a_block_diagram_has_its_blocks_groups_and_arrows():
    c = chart(BLOCKS)
    front, go, back, space, pick, data, disk = c.root.cells
    assert c.root.columns == 3 and (front.label, back.shape, pick.shape, disk.shape) == ("The front", "round", "diamond", "round")
    assert (go.shape, go.label, go.points) == ("arrow", "asks", ("right", "down")) and (space.shape, space.span) == ("space", 2)
    assert (data.label, data.span, data.columns, [cell.label for cell in data.cells]) == ("Where data is", 2, 2, ["Database", "log"])
    assert c.links == (
        CellLink("front", "log", "logs", "solid", True, False), CellLink("db", "disk", "", "dashed", True, False),
        CellLink("disk", "data", "", "thick", True, False), CellLink("pick", "disk", "", "solid", True, True),
    )  # fmt: skip
    assert summary_of(c) == "Block diagram of 7 blocks"
    assert table_of(c)[1] == ["The front", "", "log (logs)"] and ["Database", "Where data is", "Disk"] in table_of(c)


def test_the_blocks_of_a_block_diagram_lie_in_its_columns():
    page, a, b, wide = drawn("block\ncolumns 2\na b wide:2\n").iter(f"{NS}rect")
    x, y, width = ([float(each.get(name)) for each in (a, b, wide)] for name in ("x", "y", "width"))
    assert x[0] == x[2] < x[1] and y[0] == y[1] < y[2] and width[0] == width[1] < width[2] / 2


def _areas(root):
    return [tuple(float(each.get(name)) for name in ("x", "y", "width", "height")) for each in root.iter(f"{NS}rect")][1:]


def _lines(root):
    return [[tuple(map(float, point.split(","))) for point in each.get("points").split()] for each in root.iter(f"{NS}polyline")]


def _crosses(line, area):
    x, y, width, height = area
    return any(
        min(a[0], b[0]) < x + width - 0.5 and max(a[0], b[0]) > x + 0.5 and min(a[1], b[1]) < y + height - 0.5 and max(a[1], b[1]) > y + 0.5
        for a, b in zip(line, line[1:])
    )


def test_the_arrows_of_a_block_diagram_go_round_the_blocks_between_their_ends():
    names = "abcdefghi"
    links = [("a", "c"), ("a", "i"), ("c", "g"), ("b", "h"), ("i", "a"), ("d", "f"), ("e", "e")]
    root = drawn("block\ncolumns 3\n" + "\n".join(names) + "\n" + "".join(f"{a} --> {b}\n" for a, b in links))
    lines, areas = _lines(root), _areas(root)
    assert len(lines) == len(links) and not any(_crosses(line, area) for line in lines for area in areas)
    assert all(a[0] == b[0] or a[1] == b[1] for line in lines for a, b in zip(line, line[1:]))
    starts = {name: area for name, area in zip(names, areas)}
    for (source, target), line in zip(links, lines):
        for name, (x, y) in ((source, line[0]), (target, line[-1])):
            left, top, width, height = starts[name]
            assert left - 0.1 <= x <= left + width + 0.1 and top - 0.1 <= y <= top + height + 0.1


def test_the_columns_of_a_block_diagram_are_as_wide_as_what_they_hold():
    a, b, c = _areas(drawn('block\ncolumns 3\na b["A block with a long name"] c\n'))
    assert a[2] == c[2] < 100 < b[2] and a[0] > 200 and c[0] + c[2] < 700
    many = _areas(drawn("block\ncolumns 12\n" + "\n".join(f'b{at}["{"long " * at}"]' for at in range(12)) + "\n"))
    assert all(20 <= x and x + width <= 880.5 for x, _y, width, _height in many) and many[-1][2] > 2 * many[0][2]


def test_an_arrow_may_go_to_the_group_it_is_in():
    source = "block\nblock:g\na --> g\nend\n"
    assert [cell.id for cell in chart(source).root.cells] == ["g"] and drawn(source) is not None
    assert messages("block\na --> g\nblock:g\nb\nend\nb --> g\n") == [(3, "there is a block 'g' already")]


@pytest.mark.parametrize(("line", "said"), [
    ("end", '"end" without a matching "block"'), ("columns 99", "a block has 1 to 24 columns"), ("a -->", "cannot read this line: 'a -->'"),
    ("a<[\"b\"]>(north)", "a block's arrow goes right, left, up, down, x, y"), ("a [b", "cannot read this line: 'a [b'"), ("block:x", 'this block is never closed with "end"'),
])  # fmt: skip
def test_a_mistake_in_a_block_diagram_is_said_with_its_line(line, said):
    assert messages(f"block\nz\n{line}\n") == [(3, said)]


def test_a_bar_of_a_gantt_is_as_long_as_its_task():
    root = drawn("gantt\nA :2026-01-01, 2d\nB :4d\n")
    short, long = [each for each in root.iter(f"{NS}rect")][1:]
    assert float(long.get("width")) == pytest.approx(2 * float(short.get("width")), abs=0.5)
    assert float(long.get("x")) == pytest.approx(float(short.get("x")) + float(short.get("width")), abs=0.5)
    assert {"A", "B", "1 Jan", "7 Jan"} <= set(texts(root))


@pytest.mark.parametrize(
    ("length", "marks"),
    [("1ms", "0.001 s"), ("1m", "00:00:30"), ("3h", "01:30"), ("20d", "12 Jan"), ("300d", "Apr 2026"), ("30y", "2030"), ("6000y", "3000")],
)
def test_the_marks_of_a_gantts_axis_are_round_and_few(length, marks):
    root = drawn(f"gantt\ndateFormat YYYY-MM-DD\nA :2026-01-01, {length}\n")
    said = [text for text in texts(root) if text != "A"]
    assert marks in said and 2 <= len(said) <= 10


@pytest.mark.parametrize(("form", "said"), [
    ("%Y-%m-%d", "2026-02-03"), ("%d/%m/%y", "03/02/26"), ("%-d %B", "3 February"), ("%a %e %b", "Tue  3 Feb"), ("%I:%M:%S.%L %p", "05:06:07.089 PM"),
    ("week %V, day %j", "week 06, day 034"), ("%U %W", "05 05"), ("100%% %K", "100% %K"),
])  # fmt: skip
def test_an_axis_writes_dates_as_asked(form, said):
    assert written(datetime(2026, 2, 3, 17, 6, 7, 89_000), form) == said


@pytest.mark.parametrize(("asked", "said"), [
    ("tickInterval 1week", ["4 Jan", "11 Jan", "18 Jan", "25 Jan"]), ("tickInterval 1week\nweekday monday", ["5 Jan", "12 Jan", "19 Jan", "26 Jan"]),
    ("tickInterval 1month\naxisFormat %m.%Y", ["01.2026"]), ("tickInterval 10day\naxisFormat %d", ["05", "15", "25"]),
    ("tickInterval 9week", ["5 Jan", "12 Jan", "19 Jan", "26 Jan"]), ("tickInterval 1second", ["5 Jan", "12 Jan", "19 Jan", "26 Jan"]),
])  # fmt: skip
def test_the_marks_of_a_gantts_axis_are_those_asked(asked, said):
    assert [text for text in texts(drawn(f"gantt\n{asked}\nA :2026-01-01, 30d\n")) if text != "A"] == said


def test_the_marks_of_each_day_are_drawn_and_named_where_there_is_room():
    root = drawn("gantt\ntickInterval 1day\nA :2026-01-01, 60d\n")
    names = [text for text in texts(root) if text != "A"]
    assert len(list(root.iter(f"{NS}polyline"))) == 61 and 10 < len(names) < 25


def test_today_is_a_line_when_it_is_among_the_days(monkeypatch):
    monkeypatch.setattr(gantt_svg, "now", lambda: day(1, 6))
    source = "gantt\nA :2026-01-01, 10d\n"
    line = [each for each in drawn(source).iter(f"{NS}polyline")][-1].get("points")
    bar = [each for each in drawn(source).iter(f"{NS}rect")][-1]
    assert float(line.split(",")[0]) == pytest.approx(float(bar.get("x")) + float(bar.get("width")) / 2, abs=1)
    assert "Today" in texts(drawn(source))
    for other in ("gantt\ntodayMarker off\nA :2026-01-01, 10d\n", "gantt\nA :2026-02-01, 10d\n", "gantt\ndateFormat HH:mm\nA :10:00, 3h\n"):
        assert "Today" not in texts(drawn(other))


BRANCHES = "commit\nbranch late order: 3\ncommit\nbranch early\ncommit\nbranch first order: 1\ncommit\n"


@pytest.mark.parametrize(("source", "branches"), [
    (f"gitGraph\n{BRANCHES}", ("main", "early", "first", "late")),
    (f"---\nconfig:\n  gitGraph:\n    mainBranchName: trunk\n    mainBranchOrder: 2\n---\ngitGraph\n{BRANCHES}checkout trunk\n", ("early", "first", "trunk", "late")),
    (f"%%{{init: {{'gitGraph': {{'mainBranchName': 'my trunk'}}}} }}%%\ngitGraph TB:\n{BRANCHES}", ("my trunk", "early", "first", "late")),
    (f"gitGraph\n%%{{init: {{\"gitGraph\": {{\"mainBranchName\": \"master\"}}}} }}%%\n{BRANCHES}", ("master", "early", "first", "late")),
])  # fmt: skip
def test_the_branches_of_a_git_graph_have_their_order_and_the_main_one_its_name(source, branches):
    assert chart(source).branches == branches
    assert messages("gitGraph\ncommit\nbranch a order: x\n") == [(3, "a branch's order is a number: 'x'")]


def _dots(root):
    return [(float(each.get("cx")), float(each.get("cy"))) for each in root.iter(f"{NS}circle")]


def test_a_git_graph_goes_the_way_it_asks():
    commits = "commit\ncommit\nbranch b\ncommit\n"
    down, up, across = (_dots(drawn(f"gitGraph {way}:\n{commits}")) for way in ("TB", "BT", "LR"))
    assert down[0][1] < down[1][1] < down[2][1] and down[0][0] == down[1][0] < down[2][0]
    assert up == [(x, y) for (x, _), (_, y) in zip(down, reversed(down))]
    assert across[0][0] < across[1][0] < across[2][0] and across[0][1] == across[1][1] < across[2][1]
    assert _dots(drawn("gitGraph\n" + commits)) == down
    many = _dots(drawn("gitGraph LR:\n" + "commit\n" * 100))
    assert many[0][0] == many[1][0] and many[0][1] < many[1][1]


def test_names_of_points_do_not_cover_each_other():
    root = drawn("quadrantChart\n" + "".join(f"Point {at}: [0.5, 0.5{at}]\n" for at in range(3)))
    places = [(float(t.get("x")), float(t.get("y"))) for t in root.iter(f"{NS}text") if t.text and t.text.startswith("Point")]
    assert len(set(places)) == 3 and all(abs(a[0] - b[0]) > 40 or abs(a[1] - b[1]) > 15 for a in places for b in places if a != b)


BAD = "</text><image href='file:///etc/passwd'/>&\x07"


@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize(
    "source",
    [
        *ALL,
        "gantt\n" + "".join(f"section {at}\nTask {at} {BAD.replace(':', '')}:2026-01-01, {at}d\n" for at in range(200)),
        f"gantt\nsection {BAD}\nA :milestone, 2026-01-01, 0d\n",
        "journey\n" + "".join(f"section {BAD}{at}\n{'w' * 300}: 3: {BAD}, b, c, d, e, f, g\n" for at in range(200)),
        "quadrantChart\n" + "".join(f"{BAD}{'m' * 300}: [1, 0]\n" for _ in range(200)),
        f"quadrantChart\nx-axis {BAD} --> {BAD}\ny-axis {BAD}\nquadrant-2 {BAD}\n",
        "gitGraph\ncommit\n" + "".join(f'branch b{at}\ncommit msg: "{BAD}" tag: "{BAD}" tag: "{"w" * 300}"\n' for at in range(19)),
        "gitGraph\n" + f'commit id: "{"m" * 300}"\n' + "commit\n" * 199,
        "kanban\n" + "".join(f" {BAD}\n" + f"  {'m' * 300} {BAD}\n" * 20 for _ in range(10)),
        "packet\n" + "".join(f'+1: "{BAD}"\n' for _ in range(2048)),
        "sankey\n" + "".join(f'"{BAD}{at}","{"w" * 300}",{at}\n' for at in range(200)),
        "sankey\n" + "".join(f"n{at},n{at + 1},1e-9\n" for at in range(200)),
        "sankey\na,b,0\nb,c,1e15\n",
        _sankey("linkColor: gradient", "nodeAlignment: center", f'prefix: "{BAD}"', 'nodeColors: {a: "#12345678", b: red, "c": "\\"/><x"}'),
        "block\ncolumns 1\n" + "".join(f'block\nb{at}["{BAD.replace("]", "")}"]\nend\n' for at in range(50)),
        "block\n" + "block\ncolumns 24\n" * 6 + 'a["' + "w" * 300 + '"]:24 b --> a\n' + "end\n" * 6,
        "block\n" + " ".join(f"b{at}:999" for at in range(100)) + "\nb1 --> b1\nb1 --> b2\n",
        "block\ncolumns 10\n" + " ".join(f'b{at}["{"w" * (at % 9)}"]' for at in range(100)) + "\n" + "".join(f"b{at % 100} -- {BAD} --> b{at * 37 % 100}\n" for at in range(200)),
        "block\ncolumns 24\n" + " ".join(f"b{at}" for at in range(100)) + "\n" + "".join(f"b{at % 100} --> b{at * 37 % 100}\n" for at in range(200)),
    ],
)
def test_no_words_or_numbers_break_a_drawing(source, light):
    root = drawn(source, light)
    width, height = float(root.get("width")), float(root.get("height"))
    assert width == 900 and 60 < height < 8000
    assert {each.tag.removeprefix(NS) for each in root.iter()} <= {"svg", "rect", "text", "polyline", "polygon", "circle", "linearGradient", "stop"}
    assert not re.search(r"\b(nan|inf)\b", " ".join(value for each in root.iter() for value in each.attrib.values()))


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("gantt\nA :2026-01-01, 1d\n" + "B :1d\n" * 200, (202, "a gantt has at most 200 tasks")),
        ("journey\n" + "A: 1\n" * 300, (202, "a journey has at most 200 steps and 8 people")),
        ("quadrantChart\n" + "A: [0, 0]\n" * 201, (202, "a quadrantChart has at most 200 points")),
        ("gitGraph\n" + "commit\n" * 300, (202, "a gitGraph has at most 200 commits and 20 branches")),
        ("sankey\n" + "a,b,1\n" * 300, (202, "a sankey has at most 200 flows")),
        ("block\n" + " ".join(f"b{at}" for at in range(300)) + "\nc\n", (2, "a block diagram has at most 100 blocks")),
        ("block\n" + "a --> b\n" * 201 , (202, "a block diagram has at most 200 arrows")),
        ("kanban\n" + "a\n" * 30, (12, "a kanban has at most 10 columns and 200 cards")),
    ],
)
def test_too_many_of_them_are_said(source, said):
    assert messages(source) == [said]


@pytest.mark.parametrize(
    "line",
    ["a" * 100_000 + ":", ":" * 100_000, "a :" + "," * 100_000, "excludes " + "a " * 50_000, "x: [" * 25_000, "commit " + 'id:"' * 25_000,
     "a@{" + "ticket:" * 15_000, "a" + " " * 100_000 + "b", '0-1: "' + " " * 100_000, "commit " + "a" * 100_000 + ":", "x" + ":::a" * 25_000 + ": [0,"],
)
@pytest.mark.parametrize("header", ["gantt", "journey", "quadrantChart", "gitGraph", "kanban", "packet", "sankey", "block", "requirementDiagram"])
def test_a_line_made_to_be_slow_is_not(header, line):
    started = time.process_time()
    parse(f"{header}\n{line}\n")
    assert time.process_time() - started < 2


@pytest.mark.parametrize("above", [
    "\n" * 60_000, " \n" * 60_000, "nodeColors:\n" + "\n" * 60_000, "nodeColors:\n" + " " * 100_000, "nodeColors:\n" + "  a\n" * 60_000,
    "nodeColors: {" + "\n" * 60_000, "nodeColors" * 20_000, "title:" + " " * 100_000,
])  # fmt: skip
@pytest.mark.parametrize("header", ["sankey", "gitGraph", "treemap"])
def test_settings_made_to_be_slow_are_not(header, above):
    started = time.process_time()
    parse(f"---\n{above}\n---\n{header}\n")
    assert time.process_time() - started < 1


def test_the_pairs_of_a_setting_are_read_in_time_whatever_its_length():
    started = time.process_time()
    assert pairs("nodeColors:\n  a: b\n" + "\n" * 60_000 + "  c\n", "nodeColors") == {"a": "b"}
    assert time.process_time() - started < 1


def test_a_gantt_made_to_be_slow_is_not():
    started = time.process_time()
    parse("gantt\nexcludes weekends\n" + "".join(f"T :t{at}, after t{at + 1}, 3000d\n" for at in range(198)) + "T :t198, 2026-01-01, 3000d\n")
    assert time.process_time() - started < 3
