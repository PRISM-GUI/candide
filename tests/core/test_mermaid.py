import pytest

from candide.core.mermaid import (
    Block,
    ParseError,
    is_identifier,
    mermaid_blocks,
    parse,
)


def ids(parsed):
    return [b.id for b in parsed.boxes]


def box(parsed, id):
    return next(b for b in parsed.boxes if b.id == id)


def test_flowchart_shapes_and_direction():
    p = parse("flowchart LR\n  A[Parse input] --> B(Check)\n  C{Ask} --> D((End))\n  D --> E\n")
    assert p.kind == "flowchart"
    assert p.direction == "left_to_right"
    assert ids(p) == ["A", "B", "C", "D", "E"]
    assert box(p, "A").label == "Parse input"
    assert box(p, "B").label == "Check"
    assert box(p, "D").label == "End"
    assert box(p, "E").label == "E"
    assert p.errors == ()


def test_graph_td_is_top_to_bottom():
    assert parse("graph TD\nA-->B\n").direction == "top_to_bottom"
    assert parse("graph TB\nA-->B\n").direction == "top_to_bottom"
    assert parse("graph BT\nA-->B\n").direction == "top_to_bottom"
    assert parse("graph RL\nA-->B\n").direction == "left_to_right"


def test_arrow_forms():
    p = parse(
        "flowchart LR\n"
        "A --> B\nA -- calls --> B\nA -->|reads| B\nA -.-> B\nA ==> B\n"
    )
    assert p.errors == ()
    assert [(a.source, a.target) for a in p.arrows] == [("A", "B")] * 5
    assert [(a.kind, a.style, a.head, a.label, a.n) for a in p.arrows] == [
        ("uses", "solid", "arrow", "", 0),
        ("uses", "solid", "arrow", "calls", 1),
        ("uses", "solid", "arrow", "reads", 2),
        ("indirect", "dashed", "arrow", "", 3),
        ("uses", "thick", "arrow", "", 4),
    ]


def test_reverse_pair_is_its_own_arrow():
    p = parse("flowchart LR\nA --> B\nB --> A\n")
    assert [(a.source, a.target, a.n) for a in p.arrows] == [("A", "B", 0), ("B", "A", 0)]


def test_chain_makes_one_arrow_per_hop():
    p = parse("flowchart LR\nA --> B --> C\n")
    assert [(a.source, a.target) for a in p.arrows] == [("A", "B"), ("B", "C")]


def test_subgraphs_nest():
    p = parse(
        "flowchart LR\n"
        "subgraph core [Core]\n"
        "  subgraph text\n"
        "    A\n"
        "  end\n"
        "end\n"
        "B\n"
    )
    assert p.errors == ()
    assert [(g.id, g.title, g.parent) for g in p.groups] == [
        ("core", "Core", None),
        ("text", "text", "core"),
    ]
    assert box(p, "A").group == "text"
    assert box(p, "B").group is None


def test_click_sets_the_anchor():
    p = parse(
        'flowchart LR\nA --> B\nclick A "src/a.py#Field.observe"\nclick B href "x.py"\n'
    )
    assert p.errors == ()
    assert box(p, "A").anchor == "src/a.py#Field.observe"
    assert box(p, "B").anchor == "x.py"


def test_class_diagram():
    p = parse(
        "classDiagram\n"
        "  class Field {\n"
        "    +value() T\n"
        "    -subscribers_\n"
        "  }\n"
        "  Base <|-- Derived\n"
        "  A *-- B\n"
        "  A o-- C\n"
        "  A --> D\n"
        "  A ..> E\n"
        "  Field : +set(v)\n"
    )
    assert p.errors == ()
    assert p.kind == "class"
    assert p.direction == "top_to_bottom"
    field = box(p, "Field")
    assert field.members == ("+value() T", "-subscribers_", "+set(v)")
    assert field.is_class
    assert [(a.source, a.target, a.kind, a.style, a.head) for a in p.arrows] == [
        ("Derived", "Base", "extends", "solid", "triangle"),
        ("A", "B", "owns", "solid", "diamond"),
        ("A", "C", "has", "solid", "open_diamond"),
        ("A", "D", "uses", "solid", "arrow"),
        ("A", "E", "uses", "dashed", "arrow"),
    ]


def test_class_diagram_direction_line():
    assert parse("classDiagram\ndirection LR\n").direction == "left_to_right"


def test_comments_and_styling_are_ignored():
    p = parse(
        "flowchart LR\n%% note\nA --> B\nstyle A fill:#f9f\nclassDef x fill:#f00\n"
        "class A x\nlinkStyle 0 stroke:red\nA:::x --> B\n"
    )
    assert p.errors == ()
    assert ids(p) == ["A", "B"]


def test_unknown_line_is_an_error_with_its_line():
    p = parse("flowchart LR\nA --> B\nsequenceDiagram stuff\n", first_line=10)
    assert len(p.errors) == 1
    assert p.errors[0].line == 12
    assert "sequenceDiagram stuff" in p.errors[0].message
    assert p.errors == (ParseError(12, p.errors[0].message),)


def test_unclosed_subgraph_and_stray_end():
    unclosed = parse("flowchart LR\nA\nsubgraph s\nB\n")
    assert [e.line for e in unclosed.errors] == [3]
    stray = parse("flowchart LR\nA\nend\n")
    assert [e.line for e in stray.errors] == [3]


def test_unknown_header():
    p = parse("zenuml\n")
    assert [e.line for e in p.errors] == [1]
    assert "flowchart" in p.errors[0].message and "classDiagram" in p.errors[0].message


def test_mermaid_blocks():
    md = (
        "# Title\n\n```python\nx = 1\n```\n\n"
        "```mermaid\nflowchart LR\nA --> B\n```\n"
        "```mermaid\nflowchart LR\nC --> D\n```\n"
    )
    blocks = mermaid_blocks(md)
    assert blocks == [
        Block(8, "flowchart LR\nA --> B\n"),
        Block(12, "flowchart LR\nC --> D\n"),
    ]


def test_is_identifier():
    assert is_identifier("Field")
    assert not is_identifier("Parse input")
    assert not is_identifier("a.b")


def _label(node):
    p = parse(f"flowchart TD\n{node}\n")
    assert not p.errors, p.errors
    return p.boxes[0].label


@pytest.mark.parametrize(
    "node",
    [
        "A[Go on]", "A(Go on)", "A((Go on))", "A{Go on}", "A([Go on])", "A[[Go on]]", "A[(Go on)]", "A{{Go on}}",
        "A(((Go on)))", "A[/Go on/]", "A[\\Go on\\]", "A[/Go on\\]", "A>Go on]",
        'A["Go on"]', 'A("Go on")', 'A{"Go on"}', 'A(("Go on"))', 'A([ "Go on" ])',
    ],
)
def test_every_shape_gives_its_label_without_quotes(node):
    assert _label(node) == "Go on"


@pytest.mark.parametrize(
    "node, label",
    [
        ('A{"ready?<br/>no: wait<br>yes: go"}', "ready?\nno: wait\nyes: go"),
        ('A["f(x)[0] {y}"]', "f(x)[0] {y}"),
        ("A[f(x)]", "f(x)"),
        ("A[/tmp/log]", "/tmp/log"),
        ('A["say #quot;hi#quot; &lt;T&gt; #40;1#41;"]', 'say "hi" <T> (1)'),
        ('A["<b>bold</b> std::vector<int>"]', "bold std::vector<int>"),
    ],
)
def test_a_label_reads_as_mermaid_shows_it(node, label):
    assert _label(node) == label


def test_an_arrows_label_loses_its_quotes_and_stays_on_one_line():
    p = parse('flowchart TD\nA -->|"Yes<br/>go"| B\nA -- "No" --> C\nA -. "later" .-> D\n')
    assert [a.label for a in p.arrows] == ["Yes go", "No", "later"]


def test_a_node_keeps_the_shapes_that_mean_something():
    source = """flowchart TD
A([start]) --> B{"row found?"}
B --> C[(rows)]
B --> D((end))
B --> E{{prepare}}
B --> F@{ shape: diam, label: "ok?" }
B --> G@{ shape: "cyl" }
B --> H(round)
B
"""
    shapes = {box.id: box.shape for box in parse(source).boxes}
    assert shapes == {
        "A": "terminal", "B": "decision", "C": "store", "D": "terminal", "E": "card", "F": "decision", "G": "store", "H": "card",
    }


def test_a_states_choice_and_ends_have_their_shapes():
    boxes = parse("stateDiagram-v2\nstate c <<choice>>\n[*] --> Idle\nIdle --> c\nc --> [*]\n").boxes
    assert {box.id: box.shape for box in boxes} == {"c": "decision", "[*]start": "terminal", "Idle": "card", "[*]end": "terminal"}


def test_a_subgraph_has_its_own_direction():
    p = parse(
        "flowchart TD\nsubgraph row [Row]\ndirection LR\nA --> B\nsubgraph col\ndirection TB\nC\nend\nend\nsubgraph plain\nD\nend\n"
    )
    assert p.errors == ()
    assert p.direction == "top_to_bottom"
    assert [(g.id, g.parent, g.direction) for g in p.groups] == [
        ("row", None, "left_to_right"),
        ("col", "row", "top_to_bottom"),
        ("plain", None, None),
    ]


def test_a_state_has_its_own_direction():
    p = parse("stateDiagram-v2\nstate Busy {\n  direction LR\n  a --> b\n}\n")
    assert [g.direction for g in p.groups] == ["left_to_right"]


@pytest.mark.parametrize(
    "arrow, span",
    [("-->", 1), ("--->", 2), ("---->", 3), ("---", 1), ("----", 2), ("==>", 1), ("===>", 2), ("-.->", 1),
     ("-..->", 2), ("-.-", 1), ("-- yes -->", 1), ("-- yes --->", 2), ("-. maybe .->", 1), ("-. maybe ..->", 2),
     ("<-->", 1), ("--o", 1), ("---o", 2), ("-" * 200 + ">", 10)],
)  # fmt: skip
def test_a_longer_arrow_reaches_further(arrow, span):
    p = parse(f"flowchart LR\nA {arrow} B\n")
    assert p.errors == ()
    assert {a.span for a in p.arrows} == {span}


def test_an_arrow_of_a_whole_group_says_so_and_has_one_of_its_boxes():
    p = parse("flowchart LR\nA --> g --> B\nsubgraph g\nC\nD\nend\n")
    assert [(a.source, a.target, a.from_group, a.to_group) for a in p.arrows] == [("A", "C", None, "g"), ("D", "B", "g", None)]


def test_an_invisible_link_is_no_arrow_but_keeps_its_boxes_apart():
    p = parse("flowchart LR\nA ~~~ B\nA ~~~~ g\nsubgraph g\nC\nend\n")
    assert p.errors == () and p.arrows == ()
    assert [(s.source, s.target, s.span) for s in p.spacers] == [("A", "B", 1), ("A", "C", 2)]


def test_a_question_may_name_a_function_but_a_word_in_one_is_a_word():
    boxes = parse("flowchart LR\nA{is_thirsty?} --> B{ok?}\nB --> C{{two_rows}}\n").boxes
    assert {box.label: box.lookup for box in boxes} == {"is_thirsty?": True, "ok?": False, "two_rows": False}
