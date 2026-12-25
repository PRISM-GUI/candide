"""Mermaid's architecture, radar, treemap and C4 diagrams: what is read, what is said of a mistake, and the drawing."""

import re
import time
import xml.etree.ElementTree as ET

import pytest

from candide.core.chart_pictures import ChartPicture, count_of, summary_of, table_of
from candide.core.mermaid import parse
from candide.core.mermaid.model import Service, Tile, Wire
from candide.core.svg_text import steady

NS = "{http://www.w3.org/2000/svg}"

ARCHITECTURE = """architecture-beta
    title The API
    group api(cloud)[API]
    group store(database)[Storage] in api
    service db(database)[Database] in store
    service disk1(disk)["Main storage"] in store
    service server(server)[Server] in api
    service web(internet)[Web]
    junction meet in api
    db:L <-- R:server
    disk1:T -- B:db
    web:R -[HTTPS]-> L:server
    server:B -- T:meet
    server{group}:T --> B:web
"""
RADAR = """---
title: "Grades"
---
radar-beta
  axis m["Math"], s["Science"]
  axis e
  curve a["Alice"]{85, 90, 80}
  curve b["Bob"]{
    e: 70, m: 75,
    s: 85 }, c{1,2,3}
  max 100, ticks 4
  graticule polygon
"""
TREEMAP = """---
config:
  treemap:
    valueFormat: '$,.1f'
---
treemap-beta
"Products"
    "Phones": 50
    "Clothes":::big
        "Men's": 1,040
        'Women"s', 40:::big
"Rest": 10
classDef big fill:#f96,stroke:#333;
"""
C4 = """C4Container
    title The bank
    Person(customer, Customer, "A customer of the bank, <br/> with accounts", $tags="v1.0")
    System_Ext(mail, "E-mail", $descr="Exchange (old), internal")
    Container_Boundary(c1, "Internet Banking") {
        Container(web, "Web App", "Java, Spring", "Delivers the pages")
        ContainerDb(db, "Database", "SQL")
        Deployment_Node(n, "Phone", "iOS") {
        }
    }
    Boundary(b, "Others", "company")
    {
        SystemQueue_Ext(q, "Queue")
    }
    Rel(customer, web, "Uses", "HTTPS")
    BiRel(web, db, "Reads")
    Rel_Back(mail, web, "Sends")
    Rel(web, c1, "Is in")
    UpdateRelStyle(customer, web, $offsetY="60")
    UpdateLayoutConfig($c4ShapeInRow="3")
"""


def read(source):
    parsed = parse(source)
    assert parsed.errors == ()
    return parsed


def chart(source):
    return read(source).chart


def messages(source):
    return [(e.line, e.message) for e in parse(source).errors]


def drawn(source, light=False):
    return ET.fromstring(steady(ChartPicture(chart(source)).svg(light=light)))


def texts(root):
    return [each.text for each in root.iter(f"{NS}text")]


def boxes(root):
    """The rectangles after the page's own."""
    return [tuple(float(each.get(name)) for name in ("x", "y", "width", "height")) for each in root.iter(f"{NS}rect")][1:]


def test_an_architecture_has_its_services_groups_and_wires():
    c = chart(ARCHITECTURE)
    assert c.title == "The API" and [(g.id, g.title, g.parent) for g in c.groups] == [("api", "API", None), ("store", "Storage", "api")]
    assert c.services[:2] == (Service("db", "Database", "database", "store"), Service("disk1", "Main storage", "disk", "store"))
    assert c.services[-1] == Service("meet", "", "", "api", is_junction=True)
    assert c.wires[0] == Wire("db", "server", "left", "right", head_at_source=True)
    assert c.wires[2] == Wire("web", "server", "right", "left", "HTTPS", head_at_target=True)
    assert c.wires[4].from_group == "api" and c.wires[4].to_group is None
    assert summary_of(c) == "Architecture of 4 services" and count_of(c) == 4
    assert table_of(c)[4] == ["Web", "", "Server (HTTPS)"]


def test_what_a_junction_joins_is_told():
    c = chart("architecture\nservice a\nservice b\njunction j\na:R -- L:j\nj:R -- L:b\n")
    assert table_of(c)[1:] == [["a", "", "b"], ["b", "", "a"]]


def places(source, names):
    """The middle of each service, by its name."""
    said = {text.text: (float(text.get("x")), float(text.get("y"))) for text in drawn(source).iter(f"{NS}text")}
    return [said[name] for name in names]


def test_a_service_is_on_the_side_its_wires_say():
    source = "architecture\nservice a[A]\nservice b[B]\nservice c[C]\nservice d[D]\na:R --> L:b\na:B --> T:c\nd:R --> B:a\n"
    a, b, c, d = places(source, "ABCD")
    assert b[0] > a[0] and b[1] == a[1] and c[1] > a[1] and c[0] == a[0] and d[0] < a[0] and d[1] > a[1]


def test_services_wired_alike_do_not_cover_each_other_and_are_aligned_as_asked():
    wires = "".join(f"service s{at}[S{at}]\ns{at}:R --> L:hub\n" for at in (1, 2, 3))
    one, two, three = places(f"architecture\nservice hub[Hub]\n{wires}align column s3 s1 s2\n", ("S1", "S2", "S3"))
    assert one[0] == two[0] == three[0] and three[1] < one[1] < two[1]
    assert len(set(places(f"architecture\nservice hub[Hub]\n{wires}", ("S1", "S2", "S3")))) == 3


def test_a_group_frames_what_it_holds_and_nothing_else():
    source = "architecture\ngroup g[G]\nservice a[A] in g\nservice b[B] in g\nservice c[C]\na:R -- L:c\na:B -- T:b\n"
    frame = boxes(drawn(source))[0]
    a, b, c = places(source, "ABC")
    assert all(frame[0] < x < frame[0] + frame[2] and frame[1] < y < frame[1] + frame[3] for x, y in (a, b)) and c[0] > frame[0] + frame[2]


def test_a_service_is_level_with_the_one_it_leads_to_in_a_group():
    source = "architecture\nservice web[W]\ngroup g\nservice a[A] in g\nservice b[B] in g\nweb:R --> L:a\na:B --> T:b\n"
    web, a = places(source, "WA")
    assert web[1] == a[1] and len(next(drawn(source).iter(f"{NS}polyline")).get("points").split()) == 2


@pytest.mark.parametrize(("line", "said"), [
    ("service a", "there is a 'a' already"), ("service b in gone", "no group is called 'gone' yet"), ("a:R -- L:gone", "'gone' is not a service"),
    ("a:R -- L:g", "'g' is a group; name one of its services, as in web{group}:R"), ("a{group}:R -- L:in_g", "{group} is for a service in a group"),
    ("a -- b", "cannot read this line: 'a -- b'; a wire goes as in web:R --> L:db"), ("a:R -- L:a", "a wire goes from a service to another one"),
    ("align row a gone", "'gone' is not a service"),
])  # fmt: skip
def test_a_mistake_in_an_architecture_is_said_with_its_line(line, said):
    assert messages(f"architecture\nservice a\ngroup g\nservice in_g in g\n{line}\n") == [(5, said)]
    assert messages("architecture-beta\n")[0][1].startswith("nothing to draw")


def test_a_radar_has_its_axes_and_curves():
    c = chart(RADAR)
    assert (c.title, c.axes, c.low, c.high, c.ticks, c.polygon) == ("Grades", ("Math", "Science", "e"), 0, 100, 4, True)
    assert [(curve.name, curve.values) for curve in c.curves] == [("Alice", (85, 90, 80)), ("Bob", (75, 85, 70)), ("c", (1, 2, 3))]
    assert table_of(c)[:2] == [["", "Alice", "Bob", "c"], ["Math", "85", "75", "1"]]
    assert summary_of(c) == "Radar of 3 curves on 3 axes" and {"0", "25", "50", "75", "100"} <= set(texts(drawn(RADAR)))
    assert {"0", "2", "4"} <= set(texts(drawn("radar\naxis a, b, c\ncurve x{1,2,3.6}\nticks 2\n")))


@pytest.mark.parametrize(("line", "said"), [
    ("curve x{1, 2}", "2 values for 3 axes"), ("curve x{a: 1, b: 2}", "the curve needs a value for each axis, and only those: a, b, c"),
    ("curve x{1, 2, z}", "cannot read the values: they go as in {3, 5, 2} or {cost: 3, speed: 5}"), ("graticule star", "a graticule is circle or polygon"),
    ("ticks 99", "ticks are 1 to 20"), ("max much", "not a number: 'much'"), ("what", "cannot read this line: 'what'"),
    ("curve x", 'cannot read this line: it goes as in curve a["Model A"]{3, 5, 2}'),
])  # fmt: skip
def test_a_mistake_in_a_radar_is_said_with_its_line(line, said):
    assert messages(f"radar-beta\naxis a, b, c\ncurve ok{{1, 2, 3}}\n{line}\n") == [(4, said)]
    assert messages("radar\naxis a, b\ncurve x{1,2}\n")[0][1].startswith("nothing to draw")
    assert messages("radar\naxis a, b, c\ncurve x{1,2,3}\nmax -1\n") == [(1, "the max of a radar is more than its min")]


def test_a_treemap_has_its_parts():
    c = chart(TREEMAP)
    assert c.tiles == (Tile("Products", 0, (Tile("Phones", 50), Tile("Clothes", 0, (Tile("Men's", 1040), Tile('Women"s', 40))))), Tile("Rest", 10))
    assert table_of(c)[4] == ["Men's", "Products › Clothes", "$1,040.0", "91.2 %"]
    assert summary_of(c) == "Treemap of 4 parts" and "$1,040.0" in texts(drawn(TREEMAP))


def _areas(root):
    corners = [[tuple(map(float, point.split(","))) for point in each.get("points").split()] for each in root.iter(f"{NS}polygon")]
    return [(min(x for x, _ in c), min(y for _, y in c), max(x for x, _ in c), max(y for _, y in c)) for c in corners]


def test_the_tiles_of_a_treemap_are_as_large_as_their_numbers_and_apart():
    areas = _areas(drawn("treemap\n" + "".join(f'"p{at}": {at}\n' for at in range(1, 9))))
    sizes = sorted((right - left + 3) * (bottom - top + 3) for left, top, right, bottom in areas)
    assert [size / sizes[0] for size in sizes] == pytest.approx(range(1, 9), rel=0.05)
    assert not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in areas for b in areas if a is not b)


@pytest.mark.parametrize(("line", "said"), [
    ("Docs: 1", "cannot read this line: 'Docs: 1'; it goes as in \"Docs\" or \"Docs\": 12"), ('"a": -1', "a part cannot be less than 0"),
    ('  "in": 1', "'x' has a number: it cannot hold others"),
])  # fmt: skip
def test_a_mistake_in_a_treemap_is_said_with_its_line(line, said):
    assert messages(f'treemap\n"x": 1\n{line}\n') == [(3, said)]
    assert messages('treemap\n"x"\n') == [(1, 'nothing to draw: a treemap needs lines such as "Docs": 12')]


def test_a_c4_diagram_is_boxes_in_boundaries():
    p = read(C4)
    by_id = {box.id: box for box in p.boxes}
    assert (p.kind, p.direction) == ("c4", "top_to_bottom") and not any(box.lookup for box in p.boxes)
    assert (by_id["customer"].label, by_id["customer"].members) == ("Customer", ("[Person]", "A customer of the bank,", "with accounts"))
    assert by_id["mail"].members == ("[External system]", "Exchange (old), internal")
    assert by_id["web"].members == ("[Container: Java, Spring]", "Delivers the pages") and by_id["web"].group == "c1"
    assert by_id["db"].members == ("[Container database: SQL]",) and by_id["db"].shape == "store"
    assert by_id["q"].members == ("[External system queue]",) and (by_id["n"].label, by_id["n"].group) == ("Phone [iOS]", "c1")
    assert [(g.id, g.title) for g in p.groups] == [("c1", "Internet Banking [container]"), ("b", "Others [company]")]
    assert [(a.source, a.target, a.label, a.both_ways) for a in p.arrows][:3] == [
        ("customer", "web", "Uses [HTTPS]", False), ("web", "db", "Reads", True), ("web", "mail", "Sends", False),
    ]
    assert p.arrows[3].to_group == "c1"


def test_a_dynamic_c4_diagram_numbers_what_happens_and_a_box_may_lead_to_code():
    p = read('C4Dynamic\nComponent(a, "A")\nComponent(b, "B")\nRel(a, b, "asks")\nRelIndex(9, b, a, "answers", "JSON")\nclick a "src/a.py"\n')
    assert [a.label for a in p.arrows] == ["1. asks", "2. answers [JSON]"] and p.boxes[0].anchor == "src/a.py"


@pytest.mark.parametrize("line", ["Person(a)", 'Person(a, "b"', "Rel(a)", "Person a", "}", "What(a, b)", 'Boundary(b, "B") {', 'Person(a, "b" c)'])
def test_a_mistake_in_a_c4_diagram_is_said_with_its_line(line):
    assert [at for at, _said in messages(f'C4Context\nPerson(z, "Z")\n{line}\n')] == [3]


BAD = "</text><image href='file:///etc/passwd'/>&\x07"


@pytest.mark.parametrize("light", [False, True])
@pytest.mark.parametrize("source", [
    ARCHITECTURE, RADAR, TREEMAP,
    "architecture\n" + "".join(f"service s{at}({BAD.replace('(', '')})[{BAD}{'w' * 300}]\n" for at in range(100)),
    "architecture\n" + "".join(f"service s{at}[a name]\n" for at in range(100)) + "".join(f"s{at}:R -[{'w' * 300}]-> L:s{at + 1}\n" for at in range(99)),
    "architecture\n" + "".join(f"service s{at}\n" for at in range(100)) + "".join(f"s{at}:B <--> T:s{at * 7 % 99 + 1}\n" for at in range(2, 99)),
    "architecture\ngroup g0\n" + "".join(f"group g{at + 1}[{BAD}] in g{at}\n" for at in range(5)) + "service a in g5\nservice b\na{group}:L --> R:b\n",
    "radar\naxis " + ", ".join(f"a{at}[\"{BAD}{'w' * 300}\"]" for at in range(40)) + "\n" + f"curve c{{{','.join('5' * 40)}}}\n" * 8,
    "radar\naxis a, b, c\ncurve x{0, 0, 0}\n", "radar\naxis a, b, c\ncurve x{1e15, -1e15, 1e-90}\nticks 20\n", "radar\naxis a, b, c\ncurve x{5,5,5}\nmin 1\nmax 2\n",
    "treemap\n" + "".join(f'"{BAD}{at}": {at}\n' for at in range(200)), 'treemap\n"a": 1e15\n"b": 1e-90\n"c": 0\n',
    "treemap\n" + "".join(" " * at + f'"{"w" * 300}"\n' for at in range(7)) + " " * 8 + '"x": 1\n',
])  # fmt: skip
def test_no_words_or_numbers_break_a_drawing(source, light):
    started = time.process_time()
    root = drawn(source, light)
    assert time.process_time() - started < 8
    assert float(root.get("width")) == 900 and 40 < float(root.get("height")) < 8000
    assert {each.tag.removeprefix(NS) for each in root.iter()} <= {"svg", "g", "rect", "text", "polyline", "polygon", "circle"}
    assert not re.search(r"\b(nan|inf)\b", " ".join(value for each in root.iter() for value in each.attrib.values()))


@pytest.mark.parametrize(("source", "said"), [
    ("architecture\n" + "".join(f"service s{at}\n" for at in range(300)), (102, "an architecture has at most 100 services, 40 groups and 200 wires")),
    ("radar\naxis " + ",".join(f"a{at}" for at in range(99)) + "\n", (2, "a radar has at most 40 axes and 8 curves")),
    ("treemap\n" + '"a": 1\n' * 300, (202, "a treemap has at most 200 names")),
    ("C4Context\n" + "".join(f'Person(p{at}, "P")\n' for at in range(201)), (202, "a C4 diagram has at most 200 elements")),
    ('C4Context\nPerson(a, "A")\n' + 'Rel(a, a, "x")\n' * 401, (403, "a C4 diagram has at most 400 relations")),
])  # fmt: skip
def test_too_many_of_them_are_said(source, said):
    assert messages(source) == [said]


@pytest.mark.parametrize("line", [
    "a" * 100_000, "Person(" + " " * 100_000 + '"', "Person(a, " + '"b" ' * 25_000, "Person(" + ")" * 100_000 + " x", "Person(" + "$a=" * 30_000 + ")",
    "axis a" + " " * 100_000 + "[", "axis " + "a, " * 30_000 + "[", "curve a{" + "1, " * 30_000 + "x}", "curve a{" + " " * 100_000, '"a"' + " " * 100_000 + "x",
    "service a" + " " * 100_000 + "(", "service a[" + "b" * 100_000, "align row " + "a " * 50_000 + "[", "a" + "-" * 100_000 + ":R", "a:R -[" + "x" * 100_000,
])  # fmt: skip
@pytest.mark.parametrize("header", ["architecture", "radar", "treemap", "C4Context"])
def test_a_line_made_to_be_slow_is_not(header, line):
    started = time.process_time()
    parse(f"{header}\n{line}\n")
    assert time.process_time() - started < 2


def test_treemap_lines_nested_ever_deeper_are_refused():
    assert messages("treemap\n" + "".join(" " * at + '"x"\n' for at in range(12)))[0] == (10, "a treemap is at most 8 deep")
