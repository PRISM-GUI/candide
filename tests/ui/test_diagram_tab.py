"""A diagram tab: the plan drawn from a diagram's checks, its status line, and the tabs' registry."""

import dataclasses

import pytest

prism = pytest.importorskip("prism")

from candide.core.diagram_check import ArrowCheck, Resolution
from candide.core.location import Location, Position, Range
from candide.core.mermaid import parse
from candide.plugins.diagrams import Shown
from candide.ui.diagram_tab import (
    DiagramTab,
    DiagramTabs,
    diagram_plan,
    diagram_summary,
    diagram_title,
    is_diagram_key,
    legend_of,
    paint,
)

FLOW = """flowchart LR
subgraph outer["Outer"]
  subgraph inner["Inner"]
    A["Alpha"]
  end
  B["Beta"]
end
C["Gamma"]
A --> C
A -.-> C
click A "a.py#f"
"""

CLASSES = """classDiagram
class Base
class Derived
Base <|-- Derived
class Engine
class Car
Car *-- Engine
class Pool
class Thing
Pool o-- Thing
"""

KEY = "d.mmd"


def at(path, line, character=0):
    return Location(path, Range(Position(line, character), Position(line, character + 1)))


def shown_of(source, generation=1, path=None, index=0, diagram=KEY):
    return Shown(parse(source), source, path, index, 1, generation, diagram=diagram)


def found(kind="function", line=2, path="a.py"):
    return Resolution("ok", at(path, line), kind=kind, name="f")


def plan_of(source, boxes=None, arrows=None):
    return diagram_plan(shown_of(source), boxes or {}, arrows or {})


def card_of(plan, box_id):
    return next(c for c in plan.cards if c.box_id == box_id)


def test_diagram_plan_cards():
    source = (
        "flowchart LR\nA[Ok]\nB[Bad]\nC[Unk]\nD[Free]\nE[Wait]\nF[Cls]\n"
        'click A "a.py#f"\nclick B "a.py#nope"\nclick C "b.py#g"\nclick F "a.py#K"\n'
    )
    boxes = {
        "A": found(),
        "B": Resolution("broken", reason="no such symbol"),
        "C": Resolution("unknown", reason="server down"),
        "D": Resolution("unanchored"),
        "F": found("class"),
    }
    plan = plan_of(source, boxes)
    assert (card_of(plan, "A").subtitle, card_of(plan, "A").family, card_of(plan, "A").emphasis) == (
        "a.py:3",
        "function",
        "normal",
    )
    assert card_of(plan, "A").location == at("a.py", 2)
    assert card_of(plan, "F").family == "class"
    assert (card_of(plan, "B").subtitle, card_of(plan, "B").emphasis) == ("a.py#nope", "flagged")
    assert card_of(plan, "B").tooltip == "a.py#nope\nno such symbol"
    assert (card_of(plan, "C").family, card_of(plan, "C").emphasis) == ("unchecked", "normal")  # it stays readable
    assert (card_of(plan, "D").family, card_of(plan, "D").emphasis) == ("", "normal")
    assert card_of(plan, "D").location is None
    assert (card_of(plan, "E").subtitle, card_of(plan, "E").emphasis) == ("", "normal")


def test_diagram_plan_file_anchor_and_members():
    source = 'classDiagram\nclass K {\n  +run()\n}\nclick K "a.py"\n'
    boxes = {"K": Resolution("ok", at("a.py", 0), kind="file")}
    card = card_of(plan_of(source, boxes), "K")
    assert (card.family, card.subtitle, card.lines) == ("file", "a.py", ("+run()",))
    assert card.location == at("a.py", 0)


def test_a_label_of_several_lines_is_a_title_and_the_lines_under_it():
    plan = plan_of('flowchart TD\nA["walk<br/>reuse the previous index hint"]\nB["%s"]\n' % ("a long step " * 6))
    assert (card_of(plan, "A").title, card_of(plan, "A").lines) == ("walk", ("reuse the previous index hint",))
    long = card_of(plan, "B")
    assert long.lines and max(map(len, (long.title, *long.lines))) <= 44


def test_diagram_plan_links():
    plan = plan_of(CLASSES)
    links = {(l.from_, l.to): (l.style, l.head) for l in plan.links}
    assert links[("Derived", "Base")] == ("solid", "triangle")
    assert links[("Engine", "Car")] == ("solid", "diamond")
    assert links[("Thing", "Pool")] == ("solid", "open_diamond")
    flow = plan_of(FLOW)
    assert [(l.style, l.head) for l in flow.links] == [("solid", "arrow"), ("dashed", "arrow")]
    assert flow.direction == "left_to_right"


def test_diagram_plan_link_states():
    arrows = {("A", "C", 0): ArrowCheck("unconfirmed"), ("A", "C", 1): ArrowCheck("unknown", "x")}
    first, second = plan_of(FLOW, arrows=arrows).links
    assert (first.key, first.emphasis, first.label) == (("A", "C", 0), "flagged", "?")
    assert (second.emphasis, second.label) == ("muted", "")
    assert plan_of(FLOW, arrows={("A", "C", 0): ArrowCheck("confirmed")}).links[0].emphasis == "normal"


def test_an_unchecked_or_unanswered_arrow_is_not_drawn_like_a_confirmed_one():
    unchecked = plan_of(FLOW, arrows={("A", "C", 0): ArrowCheck("unchecked", "dotted arrows are not checked")})
    assert unchecked.links[0].emphasis == "muted"
    assert plan_of(FLOW).links[0].emphasis == "muted"


def test_an_arrow_that_claims_no_use_in_the_code_is_never_drawn_as_doubtful():
    unchecked = ArrowCheck("unchecked", "a transition or a relation is not a use in the code")
    source = "stateDiagram-v2\nA --> B\n"
    assert plan_of(source).links[0].emphasis == "normal"
    assert plan_of(source, arrows={("A", "B", 0): unchecked}).links[0].emphasis == "normal"


def test_an_arrow_between_steps_that_name_no_code_is_drawn_plainly():
    unchecked = {("A", "B", 0): ArrowCheck("unchecked", "the source box is unanchored")}
    steps = {"A": Resolution("unanchored"), "B": Resolution("unanchored")}
    assert plan_of("flowchart TD\nA[Read a line] --> B[Parse it]\n", steps, unchecked).links[0].emphasis == "normal"
    broken = {"A": Resolution("broken"), "B": found()}
    assert plan_of("flowchart TD\nA --> B\n", broken, unchecked).links[0].emphasis == "muted"


def test_an_ambiguous_boxs_tooltip_lists_the_other_candidates():
    boxes = {"A": Resolution("ambiguous", at("a.py", 2), kind="function", others=(at("b.py", 6), at("c.py", 0)))}
    card = card_of(plan_of("flowchart LR\nA[x]\nclick A \"#f\"\n", boxes), "A")
    assert card.tooltip == "#f\nalso: b.py:7, c.py:1"


REPORT = {"broken": [], "ambiguous": [], "unconfirmed": [], "unknown": [], "unanchored": [], "unchecked": []}


def test_the_summary_counts_what_is_wrong_and_what_is_not_checked():
    report = {**REPORT, "broken": [1, 2], "unconfirmed": [1], "unchecked": [1], "unanchored": [1, 2, 3]}
    assert diagram_summary(report, 10, 10, partial=False) == (
        "Diagram: 2 broken, 1 unconfirmed; 3 boxes and 1 arrow not checked"
    )


def test_the_summary_says_all_checked_only_when_nothing_is_left():
    assert diagram_summary(REPORT, 5, 5, partial=False) == "Diagram: all checked"
    assert diagram_summary(REPORT, 5, 5, partial=True) == "Diagram: nothing wrong so far; still indexing"
    assert diagram_summary({**REPORT, "broken": [1]}, 5, 5, partial=True) == "Diagram: 1 broken; still indexing"


def test_a_diagram_with_steps_that_name_no_code_has_nothing_wrong():
    report = {**REPORT, "unanchored": [{}]}
    assert diagram_summary(report, 5, 5, partial=False) == "Diagram: nothing wrong; 1 box not checked"


def test_the_summary_counts_the_answers_while_checks_run():
    assert diagram_summary(REPORT, 3, 7, partial=True) == "Diagram: checking… 3/7"


@pytest.mark.parametrize(
    "key, title",
    [
        ("diagram:docs/d.mmd", "◇ d.mmd"),
        ("diagram:docs/n.md#2", "◇ n.md #2"),
        ("diagram:agent:auth flow", "◇ auth flow"),
        ("diagram:agent:diagram", "◇ agent diagram"),
    ],
)
def test_titles(key, title):
    assert diagram_title(key) == title


def test_only_prefixed_keys_are_diagram_keys():
    assert is_diagram_key("diagram:d.mmd") and not is_diagram_key("d.mmd") and not is_diagram_key("diff:d.mmd")


class FakePlugin:
    """The plugin's surface a tab uses, for one or more diagrams."""

    partial = False

    def __init__(self, **shown):
        self.shown = shown
        self._boxes, self._arrows = {}, {}
        self.troubles: dict[str, str] = {}
        self.observers, self.shown_observers, self.selected, self.focused, self.forgotten = [], [], [], [], []

    def current(self, diagram=None):
        return self.shown.get(diagram)

    def boxes(self, diagram=None):
        return self._boxes

    def arrows(self, diagram=None):
        return self._arrows

    def trouble(self, diagram):
        return self.troubles.get(diagram, "")

    def checks(self, diagram, wait_seconds=0):
        return {**REPORT, "partial": self.partial}

    def select(self, kind, key, diagram=None):
        self.selected.append((kind, key, diagram))

    def focus(self, diagram):
        self.focused.append(diagram)

    def forget(self, diagram):
        self.forgotten.append(diagram)
        self.shown.pop(diagram, None)

    def observe(self, callback):
        self.observers.append(callback)
        return lambda: self.observers.remove(callback)

    def observe_shown(self, callback):
        self.shown_observers.append(callback)
        return lambda: self.shown_observers.remove(callback)

    def announce(self, diagram):
        for callback in list(self.shown_observers):
            callback(diagram)

    def arrive(self, shown):
        self.shown[shown.diagram] = shown
        self.fire(shown.diagram)

    def fire(self, diagram):
        for callback in list(self.observers):
            callback(diagram)


class Recorder:
    """A diagram that records the drawing calls and hands out ids."""

    def __init__(self):
        self.calls, self.callbacks, self._next = [], {}, 0
        self.spans, self.directions, self.groups_met = [], [], []

    def _id(self):
        self._next += 1
        return self._next

    def on_click(self, callback):
        self.callbacks["click"] = callback

    def on_activate(self, callback):
        self.callbacks["activate"] = callback

    def on_link_click(self, callback):
        self.callbacks["link"] = callback

    def add_group(self, title, parent=0, direction=None):
        self.directions.append(direction)
        self.calls.append(("add_group", title, parent))
        return self._id()

    def add(self, **fields):
        self.calls.append(("add", fields))
        return self._id()

    def connect(self, from_, to, label="", style="solid", head="arrow", emphasis="normal", span=1, both_ways=False, from_group=0, to_group=0):
        self.spans.append(span)
        self.groups_met.append((from_group, to_group))
        self.calls.append(("connect", from_, to, label, style, head, emphasis))
        return self._id()

    def __getattr__(self, name):
        return lambda *args, **more: self.calls.append((name, args, more))

    def named(self, name):
        return [c for c in self.calls if c[0] == name]


class Env:
    def __init__(self, source=FLOW, boxes=None, arrows=None):
        self.plugin = FakePlugin(**{KEY: shown_of(source)})
        self.plugin._boxes, self.plugin._arrows = boxes or {}, arrows or {}
        self.recorder = Recorder()
        self.said, self.opened = [], []
        self.tab = DiagramTab(
            self.plugin, KEY, self.recorder, open_at=self.opened.append, say=self.said.append
        )


def test_draw_paints_groups_cards_and_links():
    env = Env()
    env.tab.draw()
    recorder = env.recorder
    assert recorder.named("add_group") == [("add_group", "Outer", 0), ("add_group", "Inner", 1)]
    assert len(recorder.named("add")) == 3
    connects = recorder.named("connect")
    assert len(connects) == 2 and {(c[1], c[2]) for c in connects} == {(connects[0][1], connects[0][2])}
    names = [c[0] for c in recorder.calls]
    assert names.index("set_direction") < names.index("tidy")
    assert ("set_direction", ("left_to_right",), {}) in recorder.calls
    assert names.count("fit") == 1


def test_draw_hands_over_directions_spans_and_spacers():
    env = Env("flowchart TD\nsubgraph row\ndirection LR\nA --> B\nend\nB ---> C\nA ~~~ C\n")
    env.tab.draw()
    assert env.recorder.directions == ["left_to_right"]
    assert env.recorder.spans == [1, 2, 1]
    assert env.recorder.named("connect")[-1][4] == "hidden"


def test_an_arrow_of_a_whole_group_meets_its_frame():
    env = Env("flowchart LR\nA --> g\nsubgraph g\nB\nend\ng --> C\n")
    env.tab.draw()
    assert env.recorder.named("add_group") == [("add_group", "g", 0)] and env.recorder.groups_met == [(0, 1), (1, 0)]


def test_draw_paints_a_sequence_row_after_row():
    env = Env("sequenceDiagram\nA->>B: ask\nalt found\nNote over A,B: both\nB-->>A: yes\nelse\nB->>B: look\nend\n")
    env.tab.draw()
    calls = env.recorder.calls
    a, b = 1, 2  # the cards' ids
    rows = [c for c in calls if c[0] in ("connect", "note", "open_frame", "section", "close_frame")]
    assert rows == [
        ("connect", a, b, "ask", "solid", "arrow", "normal"),
        ("open_frame", ("alt found",), {}),
        ("note", ("both", a, b), {"side": "over"}),
        ("connect", b, a, "yes", "dashed", "arrow", "normal"),
        ("section", ("else",), {}),
        ("connect", b, b, "look", "solid", "arrow", "normal"),
        ("close_frame", (), {}),
    ]
    assert ("set_sequence", (True,), {}) in calls and len(env.tab.link_ids()) == 3


def test_clicks_select_in_this_diagram_by_mermaid_id():
    env = Env()
    env.tab.draw()
    env.tab.clicked(env.tab.card_id("A"))
    assert env.plugin.selected == [("box", "A", KEY)]
    env.recorder.callbacks["link"](env.tab.link_ids()[0])
    assert env.plugin.selected[-1] == ("arrow", ("A", "C", 0), KEY)


def test_double_click_opens_the_code():
    env = Env(
        "flowchart LR\nA[a]\nF[f]\nU[u]\nclick A \"a.py#f\"\nclick F \"a.py\"\n",
        boxes={
            "A": found(line=2),
            "F": Resolution("ok", at("a.py", 0), kind="file"),
            "U": Resolution("unanchored"),
        },
    )
    env.tab.draw()
    for box in ("A", "F", "U"):
        env.tab.activated(env.tab.card_id(box))
    assert env.opened == [at("a.py", 2), at("a.py", 0)]


def test_results_redraw_without_refitting_and_a_selection_does_not_redraw():
    env = Env()
    env.tab.draw()
    env.tab.draw()
    assert len(env.recorder.named("clear")) == 1
    env.plugin._boxes = {"A": found()}
    env.tab.draw()
    assert len(env.recorder.named("clear")) == 2


def test_the_checks_that_gave_a_box_its_line_fit_the_drawing_again():
    env = Env()
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 1
    env.plugin._boxes = {"A": found()}  # the box is where the code is now: a line more on its card
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 2
    env.plugin._arrows = {("A", "C", 0): ArrowCheck("confirmed")}
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 3


def test_a_drawing_the_user_has_taken_fits_no_more_by_itself():
    env = Env()
    env.tab.draw()
    env.tab.clicked(env.tab.card_id("A"))
    env.plugin._boxes = {"A": found()}
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 1
    env.plugin.shown[KEY] = dataclasses.replace(env.plugin.shown[KEY], generation=2)  # another text fits again
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 2
    env.plugin._boxes = {}  # and so do its checks
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 3


def test_a_new_source_refits_and_a_recheck_does_not():
    env = Env()
    env.tab.draw()
    shown = env.plugin.shown[KEY]
    env.plugin.shown[KEY] = dataclasses.replace(shown, run=shown.run + 1)
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 1
    env.plugin.shown[KEY] = dataclasses.replace(shown, generation=2)
    env.tab.draw()
    assert len(env.recorder.named("fit")) == 2


def test_the_tab_says_how_the_checks_stand():
    env = Env()
    env.tab.draw()
    assert env.said[-1] == "Diagram: checking… 0/5"
    env.plugin._boxes = {b: Resolution("unanchored") for b in "ABC"}
    env.plugin._arrows = {("A", "C", 0): ArrowCheck("confirmed"), ("A", "C", 1): ArrowCheck("confirmed")}
    env.tab.draw()
    assert env.said[-1] == env.tab.summary == "Diagram: all checked"
    env.plugin.partial = True
    env.tab.draw()
    assert env.said[-1] == "Diagram: nothing wrong so far; still indexing"


class FakeDocument:
    def __init__(self, text=""):
        self.text = text

    def set_text(self, text):
        self.text = text


class Tabs:
    """The registry over a fake plugin; posted calls run when the test says so."""

    def __init__(self):
        self.plugin = FakePlugin()
        self.queue, self.opened, self.documents, self.retitled = [], [], [], []
        self.tabs = DiagramTabs(
            self.plugin,
            post=self.queue.append,
            open_tab=self.opened.append,
            open_at=lambda location: None,
            new_diagram=Recorder,
            new_document=self._new_document,
            retitle=self.retitled.append,
        )

    def _new_document(self, text):
        self.documents.append(FakeDocument(text))
        return self.documents[-1]

    def run_posted(self):
        while self.queue:
            self.queue.pop(0)()


def test_a_diagram_shown_by_the_plugin_opens_its_tab_once_and_draws_it():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.plugin.fire("agent:x")
    assert len(env.queue) == 1
    env.run_posted()
    assert env.opened == ["diagram:agent:x"]
    assert env.documents[-1].text == "Diagram: checking… 0/5"
    env.plugin.arrive(shown_of(FLOW, 2, diagram="agent:x"))
    env.run_posted()
    assert env.opened == ["diagram:agent:x"]


def test_a_show_of_a_diagram_that_has_a_tab_brings_it_forward_and_a_result_does_not():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.run_posted()
    env.plugin.arrive(shown_of(FLOW, 2, diagram="agent:x"))
    env.run_posted()
    assert env.opened == ["diagram:agent:x"]
    env.plugin.announce("agent:x")
    env.run_posted()
    assert env.opened == ["diagram:agent:x", "diagram:agent:x"]


def test_two_tabs_draw_on_their_own_diagram():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.plugin.arrive(shown_of("flowchart LR\nP --> Q\n", diagram="agent:y"))
    env.run_posted()
    first, second = env.tabs.tab("diagram:agent:x"), env.tabs.tab("diagram:agent:y")
    assert len(first.diagram.named("add")) == 3 and len(second.diagram.named("add")) == 2


def test_closing_a_tab_forgets_its_diagram_and_late_results_draw_nothing():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.run_posted()
    drawing = env.tabs.tab("diagram:agent:x").diagram
    env.tabs.closed("diagram:agent:x")
    assert env.plugin.forgotten == ["agent:x"]
    clears = len(drawing.named("clear"))
    env.plugin.fire("agent:x")
    env.run_posted()
    assert len(drawing.named("clear")) == clears
    assert env.opened == ["diagram:agent:x"]


def test_each_tab_has_its_own_status_line_document():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.plugin.arrive(shown_of("flowchart LR\nP --> Q\n", diagram="agent:y"))
    env.run_posted()
    assert [d.text for d in env.documents] == ["Diagram: checking… 0/5", "Diagram: checking… 0/3"]


def test_focusing_a_tab_focuses_its_diagram():
    env = Tabs()
    env.plugin.arrive(shown_of(FLOW, diagram="agent:x"))
    env.run_posted()
    env.tabs.focused("diagram:agent:x")
    assert env.plugin.focused == ["agent:x"]


def test_a_closed_registry_ignores_the_plugin():
    env = Tabs()
    env.tabs.close()
    assert env.plugin.observers == []


def test_a_card_keeps_the_shape_of_its_box():
    plan = plan_of('flowchart TD\nA([start]) --> B{ok?}\nB --> C[("rows")]\nB --> D[work]\n')
    assert [card.shape for card in plan.cards] == ["terminal", "decision", "store", "card"]


def test_a_card_of_several_lines_says_where_its_code_is_in_its_tooltip():
    plan = plan_of('flowchart TD\nA["load file<br/>mmap above 20 KB"]\nclick A "a.py#f"\n', {"A": found()})
    card = card_of(plan, "A")
    assert (card.subtitle, card.tooltip, card.lines) == ("", "a.py#f\na.py:3", ("mmap above 20 KB",))


def test_a_call_the_checker_cannot_see_is_drawn_like_any_other():
    arrows = {("A", "C", 0): ArrowCheck("unknown", "the code names f", named=True), ("A", "C", 1): ArrowCheck("unknown", "timeout")}
    boxes = {"A": found(), "C": found()}
    plan = plan_of("flowchart LR\nA --> C\nA --> C\n", boxes, arrows)
    assert [link.emphasis for link in plan.links] == ["normal", "muted"]


def test_the_legend_says_what_the_colours_mean_unless_the_diagram_names_no_code():
    boxes = {"Base": found("class"), "Derived": found("class")}
    source = "classDiagram\nclass Base\nclass Derived\nBase <|-- Derived\n"
    links, families = legend_of(plan_of(source, boxes, {("Derived", "Base", 0): ArrowCheck("unconfirmed")}))
    assert ("flagged", "not found in the code") in links and ("class", "class") in families
    no_server = {name: Resolution("unknown", reason="no language server for a.py") for name in boxes}
    assert ("unchecked", "not checked") in legend_of(plan_of(source, no_server))[1]
    steps = {"A": Resolution("unanchored"), "B": Resolution("unanchored")}
    assert legend_of(plan_of("flowchart LR\nA[one] --> B[two]\n", steps)) == ([], [])


def test_the_board_shows_the_legend_of_its_colours():
    diagram = prism.Diagram()
    source = "classDiagram\nclass Base\nclass Derived\nBase <|-- Derived\n"
    boxes = {"Base": found("class"), "Derived": found("class")}
    plan = plan_of(source, boxes, {(a.source, a.target, a.n): ArrowCheck("unconfirmed") for a in parse(source).arrows})
    paint(diagram, plan)
    drawn = diagram.svg()
    assert ">not found in the code</text>" in drawn and ">class</text>" in drawn
    assert ">the code agrees</text>" not in drawn


def test_a_tab_says_where_its_block_is_now_and_what_is_wrong_with_it():
    env, key = Tabs(), "diagram:docs/n.md#1"
    env.plugin.arrive(shown_of(FLOW, diagram="docs/n.md#1"))
    env.run_posted()
    assert env.tabs.title(key) == "◇ n.md #1" and env.retitled == []
    env.plugin.arrive(dataclasses.replace(shown_of(FLOW, diagram="docs/n.md#1"), index=2))
    env.run_posted()
    assert env.tabs.title(key) == "◇ n.md #3" and env.retitled == [key]
    env.plugin.troubles["docs/n.md#1"] = "line 9: cannot read this line: 'x'"
    env.plugin.fire("docs/n.md#1")
    env.run_posted()
    assert env.documents[-1].text == "Diagram: line 9: cannot read this line: 'x'; it is drawn as it was before"
    assert diagram_title("diagram:docs/n.md#1.2", -1) == "◇ n.md #1"
