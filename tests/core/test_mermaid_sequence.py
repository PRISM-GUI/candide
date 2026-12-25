"""sequenceDiagram: participants, messages, notes and frames, in the order they are written."""

import pytest

from candide.core.mermaid import parse


def read(body):
    parsed = parse("sequenceDiagram\n" + body)
    assert parsed.errors == (), parsed.errors
    assert parsed.kind == "sequence"
    return parsed


def steps(parsed):
    return [(s.kind, s.text) for s in parsed.steps]


def test_participants_stand_in_the_order_they_are_declared_or_first_named():
    parsed = read('participant S as The store\nactor U\nU->>S: ask\nparticipant D@{ "type": "database" } as Disk\nS->>New one: hi\n')
    assert [(b.id, b.label) for b in parsed.boxes] == [("S", "The store"), ("U", "U"), ("D", "Disk"), ("New one", "New one")]
    assert not any(b.lookup for b in parsed.boxes)


@pytest.mark.parametrize(
    "arrow, style, head",
    [
        ("->", "solid", "none"), ("-->", "dashed", "none"), ("->>", "solid", "arrow"), ("-->>", "dashed", "arrow"),
        ("-x", "solid", "cross"), ("--x", "dashed", "cross"), ("-)", "solid", "open"), ("--)", "dashed", "open"),
        ("<<->>", "solid", "arrow"), ("<<-->>", "dashed", "arrow"),
    ],
)
def test_every_arrow(arrow, style, head):
    (a,) = read(f"A{arrow}B: x\n").arrows
    assert (a.source, a.target, a.label, a.style, a.head, a.kind) == ("A", "B", "x", style, head, "link")
    assert a.both_ways == arrow.startswith("<<")


def test_messages_with_activations_no_text_and_arrows_in_their_text():
    parsed = read("A ->>+ B: a -> b: c\nB-->>-A\nA->>A: think #9829; <br/>twice\n")
    assert [(a.source, a.target, a.label) for a in parsed.arrows] == [
        ("A", "B", "a -> b: c"), ("B", "A", ""), ("A", "A", "think ♥ twice"),
    ]


def test_notes_and_frames_keep_their_place_between_the_messages():
    parsed = read(
        "A->>B: one\nNote right of B: first<br/>second\nloop every day\nB->>A: two\nalt found\nA->>B: three\nelse\n"
        "note over A,B: both\nend\nend\nA->>B: four\n"
    )
    assert steps(parsed) == [
        ("message", ""), ("note", "first\nsecond"), ("frame", "loop every day"), ("message", ""), ("frame", "alt found"),
        ("message", ""), ("section", "else"), ("note", "both"), ("end", ""), ("end", ""), ("message", ""),
    ]
    first, both = (s for s in parsed.steps if s.kind == "note")
    assert (first.source, first.target, first.side) == ("B", "B", "right")
    assert (both.source, both.target, both.side) == ("A", "B", "over")


def test_a_long_note_goes_on_several_lines():
    (note,) = read("participant A\nNote over A: " + "word " * 40 + "\n").steps
    assert max(map(len, note.text.split("\n"))) <= 44


def test_numbers_when_asked():
    parsed = read("A->>B: a\nautonumber 10 5\nA->>B: b\nA->>B\nautonumber off\nA->>B: d\nautonumber\nA->>B: e\n")
    assert [a.label for a in parsed.arrows] == ["a", "10. b", "15.", "d", "1. e"]


def test_lines_that_only_change_the_looks_draw_nothing():
    parsed = read(
        "title Login\n%% a comment\nbox Aqua Servers\nparticipant A\nend\nactivate A\ndeactivate A\nlink A: Doc @ https://x.org\n"
        "create participant B\nA->>B: hi\ndestroy B\nrect rgb(0, 1, 2)\nB->>A: bye\nend\n"
    )
    assert [b.id for b in parsed.boxes] == ["A", "B"]
    assert steps(parsed) == [("message", ""), ("frame", ""), ("message", ""), ("end", "")]


def test_a_participant_named_like_a_keyword_may_speak():
    parsed = read("Title->>Links: x\nLoop->>End: y\n")
    assert [(a.source, a.target) for a in parsed.arrows] == [("Title", "Links"), ("Loop", "End")]


@pytest.mark.parametrize(
    "body, line",
    [
        ("A->>B: x\nwhat is this\n", 3), ("loop x\nA->>B: y\n", 2), ("A->>B: x\nend\n", 3), ("loop x\nelse\nend\n", 3),
        ("->>B: x\n", 2), ("A->>: x\n", 2), ("Note right of : x\n", 2), ("box Red\nparticipant A\n", 2),
    ],
)
def test_what_cannot_be_read_is_said_on_its_line(body, line):
    assert [e.line for e in parse("sequenceDiagram\n" + body).errors] == [line]


@pytest.mark.timeout(10)
@pytest.mark.parametrize("line", ["A " * 20_000, "A->>" + " " * 50_000 + ":", "Note over " + "A," * 20_000, "participant A" + " a" * 20_000, "->>" * 20_000])
def test_a_long_broken_line_is_answered_quickly(line):
    parse(f"sequenceDiagram\n{line}\n")
