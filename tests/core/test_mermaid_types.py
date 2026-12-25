"""The wider flowchart and class syntax, and the other diagram types."""

import pytest

from candide.core.mermaid import parse


def read(text):
    parsed = parse(text)
    assert parsed.errors == (), parsed.errors
    return parsed


def ends(parsed):
    return [(a.source, a.target) for a in parsed.arrows]


def labels(parsed):
    return {b.id: b.label for b in parsed.boxes}


def test_ampersands_link_every_box_of_a_group_to_every_one_of_the_next():
    assert ends(read("flowchart LR\nA & B --> C & D\n")) == [("A", "C"), ("A", "D"), ("B", "C"), ("B", "D")]


@pytest.mark.parametrize(
    "arrow, style, head",
    [
        ("---", "solid", "none"), ("---->", "solid", "arrow"), ("-.-", "dashed", "none"), ("-..->", "dashed", "arrow"),
        ("===", "thick", "none"), ("====>", "thick", "arrow"), ("--o", "solid", "arrow"), ("--x", "solid", "cross"),
    ],
)
def test_every_length_and_end_of_an_arrow(arrow, style, head):
    (one,) = read(f"flowchart LR\nA {arrow} B\n").arrows
    assert (one.source, one.target, one.style, one.head) == ("A", "B", style, head)


def test_a_two_way_arrow_is_two_and_an_invisible_one_none():
    assert ends(read("flowchart LR\nA <--> B\n")) == [("A", "B"), ("B", "A")]
    invisible = read("flowchart LR\nA ~~~ B\n")
    assert ends(invisible) == [] and list(labels(invisible)) == ["A", "B"]


def test_labels_inside_dotted_and_thick_arrows():
    parsed = read("flowchart LR\nA -. maybe .-> B == sure ==> C -- yes --- D\n")
    assert [(a.label, a.style, a.head) for a in parsed.arrows] == [
        ("maybe", "dashed", "arrow"), ("sure", "thick", "arrow"), ("yes", "solid", "none"),
    ]


def test_every_shape_is_a_box_with_its_text():
    shapes = ["([a b])", "[[a b]]", "[(a b)]", "((a b))", "(((a b)))", "{a b}", "{{a b}}", "[/a b/]", "[\\a b\\]", ">a b]"]
    parsed = read("flowchart TD\n" + "\n".join(f"N{i}{shape}" for i, shape in enumerate(shapes)))
    assert set(labels(parsed).values()) == {"a b"} and len(parsed.boxes) == len(shapes)
    assert labels(read('flowchart TD\nA@{ shape: rounded, label: "a b" }\n')) == {"A": "a b"}


def test_several_statements_on_a_line_front_matter_and_looks():
    parsed = read(
        "---\ntitle: Mine\n---\n%% note\nflowchart LR;\nA-->B; B-->C;\naccTitle: t\n"
        "classDef hot fill:#f00\nclass A hot\nA:::hot --> C\nlinkStyle 0 stroke:red\n"
    )
    assert ends(parsed) == [("A", "B"), ("B", "C"), ("A", "C")]


def test_a_semicolon_in_a_label_does_not_split_the_line():
    assert labels(read('flowchart TD\nA["i = 0; j = 1"] --> B[x; y]\n')) == {"A": "i = 0; j = 1", "B": "x; y"}


def test_a_quoted_label_runs_over_lines():
    parsed = read('flowchart TD\nA["one\ntwo"] --> B\nB --> C\n')
    assert labels(parsed)["A"] == "one\ntwo" and [a.line for a in parsed.arrows] == [2, 4]


def test_an_arrow_to_a_group_goes_to_a_box_in_it():
    parsed = read("flowchart LR\nsubgraph S [Steps]\n  A --> B\nend\nX --> S\nS --> Y\n")
    assert ends(parsed) == [("A", "B"), ("X", "A"), ("B", "Y")]
    assert "S" not in labels(parsed) and [(g.id, g.title) for g in parsed.groups] == [("S", "Steps")]


def test_a_box_named_before_its_group_is_in_it_and_stays_in_its_first_one():
    parsed = read("flowchart TD\nA --> B\nB --> C\nsubgraph one\nB\nend\nsubgraph two\nC --> B\nend\n")
    assert {b.id: b.group for b in parsed.boxes} == {"A": None, "B": "one", "C": "two"}


def test_a_group_with_only_a_title():
    (group,) = read("flowchart LR\nsubgraph Two words\nA\nend\n").groups
    assert group.title == "Two words"


def test_only_a_plain_shape_may_name_a_symbol():
    parsed = read("flowchart LR\nA[Field] --> B{Ready}\nB --> C([Start])\n")
    assert {b.label: b.lookup for b in parsed.boxes} == {"Field": True, "Ready": False, "Start": False}


def test_class_generics_counts_notes_and_namespaces():
    parsed = read(
        "classDiagram\nnamespace core {\n  class List~T~ {\n    +push(T item)\n    List~int~ copy\n  }\n}\n"
        'class Item\nList~T~ "1" *-- "many" Item : holds\nnote for Item "a note"\n<<interface>> Item\nItem : +name\n'
    )
    list_, item = parsed.boxes
    assert (list_.id, list_.group, list_.members) == ("List", "core", ("+push(T item)", "List<int> copy"))
    assert item.members == ("a note", "<<interface>>", "+name")
    (arrow,) = parsed.arrows
    assert arrow.kind == "owns" and arrow.label == "holds 1 : many"


@pytest.mark.parametrize(
    "relation, source, target, kind, style",
    [
        ("A <|-- B", "B", "A", "extends", "solid"), ("A --|> B", "A", "B", "extends", "solid"),
        ("A <|.. B", "B", "A", "extends", "dashed"), ("A ..|> B", "A", "B", "extends", "dashed"),
        ("A *-- B", "A", "B", "owns", "solid"), ("A --* B", "B", "A", "owns", "solid"),
        ("A o-- B", "A", "B", "has", "solid"), ("A --o B", "B", "A", "has", "solid"),
        ("A ..> B", "A", "B", "uses", "dashed"), ("A <-- B", "B", "A", "uses", "solid"),
    ],
)
def test_every_class_relation_whichever_way_it_is_written(relation, source, target, kind, style):
    (arrow,) = read(f"classDiagram\n{relation}\n").arrows
    assert (arrow.source, arrow.target, arrow.kind, arrow.style) == (source, target, kind, style)


def test_states_with_starts_ends_descriptions_notes_and_nested_ones():
    parsed = read(
        "stateDiagram-v2\ndirection LR\n[*] --> Idle\nIdle --> Busy : start\nBusy: Working hard\n"
        "state Busy2 {\n  [*] --> Inner\n  Inner --> [*]\n}\nstate check <<choice>>\nBusy --> check\ncheck --> [*]\n"
        "note right of Idle : waits\nnote left of Inner\n  two\n  lines\nend note\n"
    )
    assert parsed.kind == "state" and parsed.direction == "left_to_right"
    assert labels(parsed)["Busy"] == "Working hard" and labels(parsed)["check"] == "choice"
    assert ends(parsed)[:2] == [("[*]start", "Idle"), ("Idle", "Busy")] and parsed.arrows[1].label == "start"
    inside = {b.id for b in parsed.boxes if b.group == "Busy2"}
    assert inside == {"Busy2[*]start", "Inner", "Busy2[*]end"} and "[*]end" in labels(parsed)
    members = {b.id: b.members for b in parsed.boxes}
    assert members["Idle"] == ("waits",) and members["Inner"] == ("two", "lines")
    assert not any(b.lookup for b in parsed.boxes) and {a.kind for a in parsed.arrows} == {"link"}


def test_entities_with_attributes_and_counts():
    parsed = read(
        'erDiagram\nCUSTOMER ||--o{ ORDER : places\nORDER }|..|{ "LINE ITEM" : contains\n'
        'CUSTOMER {\n  string name PK "the full name"\n  int age\n}\np[Person] {\n}\n'
    )
    assert parsed.kind == "er" and labels(parsed)["p"] == "Person"
    assert [(a.label, a.style, a.head) for a in parsed.arrows] == [
        ("places (1 : 0..*)", "solid", "none"), ("contains (1..* : 1..*)", "dashed", "none"),
    ]
    customer = next(b for b in parsed.boxes if b.id == "CUSTOMER")
    assert customer.members == ("string name PK — the full name", "int age")


def test_a_mindmap_follows_the_indent():
    parsed = read("mindmap\n  root((The plan))\n    Now\n      Read\n    Later\n      ::icon(fa fa-book)\n      id[Write it]\n")
    names = labels(parsed)
    assert [(names[a.source], names[a.target]) for a in parsed.arrows] == [
        ("The plan", "Now"), ("Now", "Read"), ("The plan", "Later"), ("Later", "Write it"),
    ]


@pytest.mark.parametrize(
    "text, line",
    [
        ("stateDiagram-v2\nA --> B\nwhat is this\n", 3), ("stateDiagram-v2\nstate S {\nA --> B\n", 2),
        ("erDiagram\nA {\nint x\n", 2), ("flowchart LR\nA --> B\nA --> \n", 3), ("classDiagram\nclass A {\n+x\n", 2),
        ("gantt\ntitle A\n", 1), ("---\ntitle: x\n", 1),
    ],
)
def test_what_cannot_be_read_is_said_on_its_line(text, line):
    assert [error.line for error in parse(text).errors] == [line]


@pytest.mark.timeout(10)
@pytest.mark.parametrize("line", ["A" + " -- x" * 4000, "A[" * 4000, "A & " * 4000, 'A["' + "x" * 50_000, "A --" + "-" * 20_000 + " "])
def test_a_long_broken_line_is_refused_quickly(line):
    assert parse(f"flowchart LR\n{line}\n").errors


@pytest.mark.parametrize("header, arrows", [
    ("graph TD; A-->B; B-->C;", [("A", "B"), ("B", "C")]),
    ("stateDiagram-v2\nA --> B; B --> C;", [("A", "B"), ("B", "C")]),
    ("classDiagram\nA <|-- B; C --> D;", [("B", "A"), ("C", "D")]),
    ("sequenceDiagram\nA->>B: ask; B-->>A: answer;", [("A", "B"), ("B", "A")]),
    ("sequenceDiagram; A->>B: one; loop again; B->>A: two; end", [("A", "B"), ("B", "A")]),
])
def test_statements_of_one_line(header, arrows):
    assert ends(read(header + "\n")) == arrows


def test_a_semicolon_that_ends_no_statement_stays():
    assert read("sequenceDiagram\nA->>B: wait; then go\n").arrows[0].label == "wait; then go"
    assert read("stateDiagram\nA --> B: x #lt;\nB --> C: #gt; y;\n").arrows[0].label == "x <"
    assert labels(read('flowchart LR\nA["one; two"]; B[#quot;b#quot;]\n')) == {"A": "one; two", "B": '"b"'}


def test_a_part_of_a_line_that_cannot_be_read_is_said_alone():
    assert [(e.line, e.message) for e in parse("stateDiagram\nA --> B; what is this\n").errors] == [
        (2, "cannot read this line: 'what is this'")
    ]


def test_a_class_written_on_one_line():
    parsed = read("classDiagram\nclass A { +int x; +run() List~int~ }\nclass B[\"The B\"] {}\nclass C {\n+y\n+z }\nclass D { +w\n+v\n}\nA --> D\n")
    assert {box.id: box.members for box in parsed.boxes} == {
        "A": ("+int x", "+run() List<int>"), "B": (), "C": ("+y", "+z"), "D": ("+w", "+v"),
    }


def test_an_entity_written_on_one_line():
    parsed = read('erDiagram\nCAR { string plate PK "its plate" int doors }\nOWNER { }\nROAD {\nstring name\nint length }\n')
    assert {box.id: box.members for box in parsed.boxes} == {
        "CAR": ("string plate PK — its plate", "int doors"), "OWNER": (), "ROAD": ("string name", "int length"),
    }


@pytest.mark.timeout(10)
@pytest.mark.parametrize("line", ["A { " + "a" * 50_000, "A { " + "a " * 50_000, "A " + ";" * 50_000 + "x", "#" * 50_000, " " * 50_000 + ";" * 50_000])
def test_a_long_broken_line_of_an_entity_is_answered_quickly(line):
    parse(f"erDiagram\n{line}\n")


REQUIREMENTS = """requirementDiagram
    direction LR
    functionalRequirement "test req" {
    id: 1.1
    text: "the test text."
    risk: High
    verifyMethod: Test
    }
    element entity:::big {
    type: simulation
    docRef: a/b.md
    }
    designConstraint small { }
    entity - satisfies -> "test req"
    "test req" <- copies - other
    small - contains -> entity
    classDef big fill:#f00
"""


def test_a_requirement_diagram():
    parsed = read(REQUIREMENTS)
    assert (parsed.kind, parsed.direction) == ("requirement", "left_to_right")
    assert {box.id: box.members for box in parsed.boxes} == {
        "test req": ("<<functional requirement>>", "id: 1.1", "the test text.", "risk: High", "verified by: Test"),
        "entity": ("<<element>>", "type: simulation", "document: a/b.md"), "small": ("<<design constraint>>",), "other": (),
    }  # fmt: skip
    assert [(a.source, a.target, a.label, a.style) for a in parsed.arrows] == [
        ("entity", "test req", "satisfies", "dashed"), ("other", "test req", "copies", "dashed"), ("small", "entity", "contains", "solid"),
    ]  # fmt: skip
    assert not any(box.lookup for box in parsed.boxes)


@pytest.mark.parametrize("line", ["a - likes -> b", "requirement a { id: 1", "requirement a {\nid: 1", "requirement a {\ncolour: red\n}"])
def test_a_requirement_diagrams_mistakes_are_said(line):
    assert parse(f"requirementDiagram\n{line}\n").errors
