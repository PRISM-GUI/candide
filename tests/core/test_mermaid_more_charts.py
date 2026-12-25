"""Mermaid's gantt, journey, quadrantChart, gitGraph, kanban and packet: what is read, what is said of a mistake, and the drawing."""

import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import pytest

from candide.core.chart_pictures import ChartPicture, count_of, summary_of, table_of
from candide.core.mermaid import parse
from candide.core.mermaid.model import Bits, Card, JourneyStep, Point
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
ALL = [GANTT, JOURNEY, QUADRANTS, GIT, KANBAN, PACKET]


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
    ],
)
def test_no_words_or_numbers_break_a_drawing(source, light):
    root = drawn(source, light)
    width, height = float(root.get("width")), float(root.get("height"))
    assert width == 900 and 60 < height < 8000
    assert {each.tag.removeprefix(NS) for each in root.iter()} <= {"svg", "rect", "text", "polyline", "polygon", "circle"}
    assert not re.search(r"\b(nan|inf)\b", " ".join(value for each in root.iter() for value in each.attrib.values()))


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("gantt\nA :2026-01-01, 1d\n" + "B :1d\n" * 200, (202, "a gantt has at most 200 tasks")),
        ("journey\n" + "A: 1\n" * 300, (202, "a journey has at most 200 steps and 8 people")),
        ("quadrantChart\n" + "A: [0, 0]\n" * 201, (202, "a quadrantChart has at most 200 points")),
        ("gitGraph\n" + "commit\n" * 300, (202, "a gitGraph has at most 200 commits and 20 branches")),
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
@pytest.mark.parametrize("header", ["gantt", "journey", "quadrantChart", "gitGraph", "kanban", "packet"])
def test_a_line_made_to_be_slow_is_not(header, line):
    started = time.monotonic()
    parse(f"{header}\n{line}\n")
    assert time.monotonic() - started < 2


def test_a_gantt_made_to_be_slow_is_not():
    started = time.monotonic()
    parse("gantt\nexcludes weekends\n" + "".join(f"T :t{at}, after t{at + 1}, 3000d\n" for at in range(198)) + "T :t198, 2026-01-01, 3000d\n")
    assert time.monotonic() - started < 3
