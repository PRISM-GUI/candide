"""Mermaid's timeline, and the kinds that are not read."""

import time

import pytest

from candide.core.mermaid import parse

SOURCE = """timeline
    title History of Social Media
    section The first
        2002 : LinkedIn
        2004 : Facebook<br>at Harvard : "Google: mail"
             : see https://a.b/c
    section Later
        2005 : YouTube;
        2006
"""


def test_a_timeline_has_a_card_a_period_and_a_frame_a_section():
    p = parse(SOURCE)
    assert p.errors == () and p.kind == "timeline" and p.direction == "left_to_right"
    assert [(b.label, b.members, b.group) for b in p.boxes] == [
        ("2002", ("LinkedIn",), "s1"),
        ("2004", ("Facebook at Harvard", '"Google', 'mail"', "see https://a.b/c"), "s1"),
        ("2005", ("YouTube",), "s2"),
        ("2006", (), "s2"),
    ]
    assert [(g.title, g.parent) for g in p.groups] == [("The first", None), ("Later", None)]
    assert [(a.source, a.target, a.head, a.kind) for a in p.arrows] == [(f"p{n}", f"p{n + 1}", "none", "link") for n in (1, 2, 3)]
    assert not any(b.lookup for b in p.boxes)


def test_a_timeline_from_the_top_down_and_a_long_event():
    p = parse("timeline TD\nnow : " + "many words " * 10)
    assert p.direction == "top_to_bottom" and len(p.boxes[0].members) == 3 and p.boxes[0].group is None


def test_a_timelines_mistakes():
    assert [(e.line, e.message) for e in parse("timeline\n: what\n").errors] == [
        (2, "what happened comes after a period: 2004 : what happened")
    ]
    assert parse("timeline\ntitle x\n").errors[0].line == 1


def test_a_long_timeline_is_read_fast():
    started = time.monotonic()
    assert not parse("timeline\n" + "a" + " " * 100_000 + ": b" * 30_000 + "\n" + "c : d\n" * 3000).errors
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("kind", ["gantt", "gitGraph:", "quadrantChart", "sankey-beta", "C4Context", "journey"])
def test_a_kind_that_is_not_read_says_so(kind):
    p = parse(f"%% x\n{kind}\n  title A\n")
    assert [(e.line, e.message.partition(";")[0]) for e in p.errors] == [(2, f"Candide does not read Mermaid's {kind.split('-')[0].rstrip(':')}")]
