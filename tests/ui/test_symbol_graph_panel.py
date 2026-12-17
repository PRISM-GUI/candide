import dataclasses
import threading
import time
from concurrent.futures import Future

import pytest

prism = pytest.importorskip("prism")

from candide.core.code_model import Call, CodeModel, HierarchyItem, Symbol, Unavailable
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.module_map import FolderView, Node
from candide.core.symbol_graph import Answer, Related, SymbolNode
from candide.core.diagram_check import ArrowCheck, Resolution
from candide.core.location import Location, Position, Range
from candide.core.mermaid import parse
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import symbol_graph as symbol_graph_plugin
from candide.plugins.diagrams import Shown
from candide.plugins.symbol_graph import ChangedEntry, Changes, SymbolGraphPlugin
from candide.ui.context_menus import editor_items
from candide.ui.symbol_graph_panel import (
    Card,
    MoreSource,
    Plan,
    SymbolGraphPanel,
    diagram_plan,
    diagram_summary,
    module_plan,
    register_commands,
    symbol_plan,
)

SOURCE = "def f():\n    pass\n\ndef g():\n    f()\n\ndef h():\n    g()\n"


def span(line, character=0):
    return Range(Position(line, character), Position(line, character + 1))


def at(path, line, character=0):
    return Location(path, span(line, character))


def item(name, line, kind="function", path="a.py"):
    return HierarchyItem(name, kind, at(path, line))


def call(name, line, **more):
    return Call(item(name, line, **more), ())


def done(value):
    future = Future()
    future.set_result(value)
    return future


class Provider:
    """What each relation answers: a list, a Future, or an exception; per (relation, line) first."""

    def __init__(self, symbols=()):
        self.answers = {}
        self.symbols = list(symbols)
        self.definitions = None

    def wait_ready(self, timeout):
        return True

    indexing = False

    def _answer(self, relation, loc):
        value = self.answers.get((relation, loc.range.start.line), self.answers.get(relation, []))
        if isinstance(value, Future):
            return value
        if isinstance(value, Exception):
            failed = Future()
            failed.set_exception(value)
            return failed
        return done(value)

    def incoming_calls_async(self, loc):
        return self._answer("callers", loc)

    def outgoing_calls_async(self, loc):
        return self._answer("callees", loc)

    def supertypes_async(self, loc):
        return self._answer("supertypes", loc)

    def subtypes_async(self, loc):
        return self._answer("subtypes", loc)

    def document_symbols_async(self, path):
        return done(self.symbols)

    def definition_async(self, loc):
        return done([loc] if self.definitions is None else self.definitions)



class Spy:
    """A diagram that remembers which of its methods were called."""

    def __init__(self, inner):
        self._inner, self.calls = inner, []

    def __getattr__(self, name):
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute
        return lambda *args, **more: (self.calls.append(name), attribute(*args, **more))[1]


class Env:
    def __init__(self, root, provider, diagrams=None, diagram=None):
        workspace = Workspace(root)
        languages = Languages.load_builtin()
        documents = Documents(languages, workspace)
        self.core = Core(
            workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
        )
        self.core.diagrams = diagrams
        self.core.code_model.add_provider("python", provider)
        self.plugin = SymbolGraphPlugin(self.core, None)
        self.provider = provider
        self.queue = None  # a list makes the worker's jobs wait until the test runs them
        self.said, self.opened, self.listed, self.revealed = [], [], [], []
        self.more = MoreSource()
        self.caret_at = at("a.py", 3, 4)
        self.diagram = diagram or prism.Diagram()
        self.spy = Spy(self.diagram)
        self.panel = SymbolGraphPanel(
            self.core,
            self.plugin,
            self.spy,
            caret=lambda: self.caret_at,
            open_at=self.opened.append,
            say=self.said.append,
            show_list=self.listed.append,
            more=self.more,
            reveal=lambda: self.revealed.append(1),
            spawn=lambda work: work() if self.queue is None else self.queue.append(work),
        )

    def titles(self):
        return [card.title for card in self.panel.plan.cards]

    def edges(self):
        titles = self.titles()
        return {(titles[a], titles[b]) for a, b in self.panel.plan.links}

    def card(self, title):
        return next(i for i, card in enumerate(self.panel.plan.cards) if card.title == title)

    def activate(self, title):
        self.panel.activated(self.panel.card_id(self.card(title)))

    def click(self, title):
        self.panel.clicked(self.panel.card_id(self.card(title)))


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text(SOURCE)
    return tmp_path


def make(project, per_line=None, diagrams=None, **answers):
    symbols = [
        Symbol("f", "function", at("a.py", 0, 4)),
        Symbol("g", "function", at("a.py", 3, 4)),
        Symbol("h", "function", at("a.py", 6, 4)),
    ]
    provider = Provider(symbols)
    provider.answers.update(answers)
    provider.answers.update(per_line or {})
    return Env(project, provider, diagrams=diagrams)


def test_show_draws_the_centre_with_its_callers_and_callees_linked(project):
    env = make(project, callers=[call("h", 6)], callees=[call("f", 0)])
    env.panel.show("a.py", 3, 4)
    assert env.titles() == ["g", "h", "f"]
    assert env.edges() == {("h", "g"), ("g", "f")}
    assert len(env.diagram.cards()) == 3
    assert env.panel.plan.pinned == (0,)


def test_supertypes_link_into_the_centre_and_subtypes_out_of_it(project):
    env = make(project, supertypes=[item("Base", 0, "class")], subtypes=[item("Sub", 6, "class")])
    env.panel.show("a.py", 3, 4)
    assert env.edges() == {("g", "Base"), ("Sub", "g")}


def test_families_follow_the_kind_and_externals(project):
    env = make(
        project,
        callers=[call("m", 6, kind="method"), call("C", 7, kind="class"), call("sys", 8, path="/usr/include/x.h")],
    )
    env.panel.show("a.py", 3, 4)
    families = {card.title: card.family for card in env.panel.plan.cards}
    assert families == {"g": "function", "m": "method", "C": "class", "sys": "external"}


def test_twenty_callers_give_twelve_cards_and_a_plus_eight_more(project):
    env = make(project, callers=[call(f"c{i}", 10 + i) for i in range(20)])
    env.panel.show("a.py", 3, 4)
    assert len(env.panel.plan.cards) == 1 + 12 + 1
    assert env.titles()[-1] == "+8 more"
    assert ("+8 more", "g") in env.edges()


def test_clicking_the_more_card_lists_the_rest_and_a_row_recentres(project):
    env = make(project, callers=[call(f"c{i}", 10 + i) for i in range(20)])
    env.panel.show("a.py", 3, 4)
    env.click("+8 more")
    assert env.listed[-1] is True
    assert [env.more.label(env.more.root_at(i)) for i in range(env.more.root_count())][0].startswith("c12")
    assert env.more.root_count() == 8
    env.panel.more_chosen(env.more.root_at(2))
    assert env.panel.plan.cards[0].title == "c14"


def test_activating_a_caller_recentres_and_back_and_forward_walk_the_history(project):
    env = make(project, per_line={("callers", 3): [call("h", 6)]})
    env.panel.show("a.py", 3, 4)
    env.activate("h")
    assert env.panel.plan.cards[0].title == "h"
    env.panel.back()
    assert env.panel.plan.cards[0].title == "g"
    env.panel.forward()
    assert env.panel.plan.cards[0].title == "h"
    env.panel.forward()
    assert env.panel.plan.cards[0].title == "h"


def test_a_new_centre_after_back_drops_the_forward_history(project):
    env = make(project, callers=[call("h", 6)])
    env.panel.show("a.py", 3, 4)
    env.activate("h")
    env.panel.back()
    env.panel.show("a.py", 0, 4)
    env.panel.forward()
    assert env.panel.plan.cards[0].title == "f"


def test_an_unavailable_relation_is_a_muted_card_with_the_reason(project):
    env = make(project, callees=Unavailable("no outgoing calls here"))
    env.panel.show("a.py", 3, 4)
    card = env.panel.plan.cards[env.card("callees: not available")]
    assert (card.subtitle, card.family) == ("no outgoing calls here", "unavailable")
    assert ("g", "callees: not available") in env.edges()


def test_a_recursive_centre_says_so(project):
    itself = Call(HierarchyItem("g", "function", at("a.py", 3, 4)), ())
    env = make(project, callers=[itself])
    env.panel.show("a.py", 3, 4)
    assert env.panel.plan.cards[0].subtitle == "recursive"


def test_a_symbol_card_shows_its_location_on_hover_not_in_its_body(project):
    env = make(project)
    env.panel.show("a.py", 3, 4)
    card = env.panel.plan.cards[0]
    assert (card.subtitle, card.tooltip) == ("", "a.py:4")


def test_the_centre_appears_before_any_relation_arrives(project):
    pending = Future()
    env = make(project, callers=pending)
    env.panel.show("a.py", 3, 4)
    assert env.titles() == ["g"]
    pending.set_result([call("h", 6)])
    assert env.titles() == ["g", "h"]


def test_a_late_answer_for_an_old_centre_is_ignored(project):
    pending = Future()
    env = make(project, per_line={("callers", 3): pending})
    env.panel.show("a.py", 3, 4)
    env.panel.show("a.py", 0, 4)
    pending.set_result([call("h", 6)])
    assert env.titles() == ["f"]


def test_clicking_a_card_closes_the_more_list(project):
    env = make(project, callers=[call("h", 6)])
    env.panel.show("a.py", 3, 4)
    env.click("h")
    assert env.listed[-1] is False
    assert env.opened == []


def test_activating_an_external_card_opens_it_in_the_editor(project):
    env = make(project, callers=[call("sys", 8, path="/usr/include/x.h")])
    env.panel.show("a.py", 3, 4)
    env.activate("sys")
    assert env.opened == [at("/usr/include/x.h", 8)]
    assert env.panel.plan.cards[0].title == "g"


def test_the_caret_on_whitespace_leaves_the_graph_and_says_why(project):
    env = make(project, callers=[call("h", 6)])
    env.panel.show("a.py", 3, 4)
    env.provider.definitions = []
    env.panel.show_symbol()
    assert env.titles() == ["g", "h"]
    assert env.said[-1] == "No symbol at a.py:4:5"


def test_show_symbol_without_a_caret_says_so(project):
    env = make(project)
    env.caret_at = None
    env.panel.show_symbol()
    assert "caret" in env.said[-1]


def changed(name, line, deleted=False, callers=Answer("ok")):
    node = None if deleted else SymbolNode(name, "function", at("a.py", line, 4), True)
    reason = Answer("unavailable", "the definition was deleted")
    return ChangedEntry(name, node, "a.py", reason if deleted else callers)


def callers_of(*pairs):
    return Answer(
        "ok",
        items=tuple(Related(SymbolNode(n, "function", at("a.py", l, 4), True)) for n, l in pairs),
    )


def changes_of(*entries, **more):
    return lambda ref="", limit=50: Changes("ok", total=len(entries), entries=tuple(entries), **more)


def test_show_changes_pins_the_changed_symbols_with_callers_on_their_left(project):
    env = make(project)
    env.plugin.changes = changes_of(
        changed("f", 0, callers=callers_of(("g", 3))),
        changed("g", 3, callers=callers_of(("h", 6))),
        changed("old", 0, deleted=True),
    )
    env.panel.show_changes("HEAD~1")
    assert env.titles() == ["f", "g", "h"]
    assert env.edges() == {("g", "f"), ("h", "g")}
    assert env.panel.plan.pinned == (0, 1)
    assert "old" in env.said[-1] and "deleted" in env.said[-1]


def test_show_changes_when_unavailable_says_why(project):
    env = make(project)
    env.plugin.changes = lambda ref="", limit=50: Changes("unavailable", "no git repository")
    env.panel.show_changes()
    assert env.said[-1] == "no git repository"


def test_the_more_source_is_a_flat_tree(project):
    source = MoreSource()
    source.show(["x", "y"])
    assert (source.root_count(), source.child_count(source.root_at(0)), source.has_children(0)) == (2, 0, False)


def test_the_editor_menu_offers_the_graph():
    assert "Show in symbol graph" in editor_items()


def test_the_commands_are_registered(project):
    env = make(project)
    register_commands(env.core, env.panel)
    names = {info.name for info in env.core.commands.list()}
    assert {
        "graph.show_symbol",
        "graph.show",
        "graph.show_changes",
        "graph.show_modules",
        "graph.back",
        "graph.forward",
    } <= names
    env.core.commands.run("graph.show", path="a.py", line=3, character=4)
    assert env.titles() == ["g"]


def test_unavailable_callers_of_a_changed_symbol_are_shown_as_such(project):
    env = make(project)
    env.plugin.changes = changes_of(changed("f", 0, callers=Answer("unavailable", "server down")))
    env.panel.show_changes()
    card = env.panel.plan.cards[env.card("callers: not available")]
    assert card.subtitle == "server down"
    assert ("callers: not available", "f") in env.edges()


def test_show_says_the_symbol_and_asks_for_the_panel_to_come_forward(project):
    env = make(project)
    env.panel.show("a.py", 3, 4)
    assert env.said[-1] == "Symbol graph: g"
    assert env.revealed == [1]


def test_show_changes_asks_for_the_panel_too(project):
    env = make(project)
    env.plugin.changes = changes_of(changed("f", 0))
    env.panel.show_changes()
    assert env.revealed == [1]
    assert env.said[-1].startswith("Symbol graph: ")


def test_an_older_locate_answering_last_is_ignored(project):
    env = make(project)
    env.queue = []
    env.panel.show("a.py", 0, 4)
    env.panel.show("a.py", 3, 4)
    newer, older = env.queue[1], env.queue[0]
    newer()
    older()
    assert env.titles() == ["g"]


def test_mutual_recursion_is_two_cards_and_both_links(project):
    f = HierarchyItem("f", "function", at("a.py", 0, 4))
    env = make(project, callers=[Call(f, ())], callees=[Call(f, ())])
    env.panel.show("a.py", 3, 4)
    assert env.titles() == ["g", "f"]
    assert env.edges() == {("f", "g"), ("g", "f")}


def test_a_failing_provider_gives_a_card_and_the_next_show_still_works(project):
    env = make(project, callers=RuntimeError("boom"))
    env.panel.show("a.py", 3, 4)
    assert env.panel.plan.cards[env.card("callers: not available")].subtitle == "boom"
    env.provider.answers["callers"] = [call("h", 6)]
    env.panel.show("a.py", 0, 4)
    assert env.titles()[0] == "f"
    assert "h" in env.titles()


def test_a_target_that_is_not_a_symbol_is_said_not_drawn(project):
    env = make(project)
    env.provider.symbols = []
    env.panel.show("a.py", 3, 4)
    assert env.said[-1].startswith("not a function, method or class")
    assert env.titles() == []


def test_the_window_has_the_panel_draws_a_card_and_raises_it(project):
    from candide.app import build_window
    from candide.core.core import open_workspace
    core = open_workspace(project)
    if core.symbol_graph is None:  # an environment installed before the plugin existed
        symbol_graph_plugin.activate(core)
    window = build_window(core)
    try:
        assert "symbol_graph" in [name for name, _title, _build in window.core.panels.entries()]
        with prism.headless(window, timeout=10) as app:
            node = SymbolNode("f", "function", at("a.py", 0, 4), True)
            window._symbols._centre(node, push=True)
            assert [card.title for card in window._symbols.plan.cards][0] == "f"
            window._reveal_symbol_graph()
            app.wait_until(lambda: _active(window.layout.value, "symbol_graph"), 5)
    finally:
        window.close()


def _active(node, name):
    if name in node.get("panels", []):
        return node["panels"][node["active"]] == name
    return any(_active(part, name) for part in node.get("parts", []))


def test_the_centre_among_its_own_callers_is_one_card_and_no_self_link():
    centre = SymbolNode("g", "function", at("a.py", 3, 4), True)
    plan = symbol_plan(centre, {"callers": Answer("ok", items=(Related(centre),))})
    assert [card.title for card in plan.cards] == ["g"]
    assert plan.links == ()


def test_a_card_click_while_a_locate_is_pending_drops_that_locate(project):
    env = make(project, callers=[call("h", 6)])
    env.panel.show("a.py", 3, 4)
    env.queue = []
    env.panel.show("a.py", 0, 4)
    env.click("h")
    env.queue[0]()
    assert env.panel.plan.cards[0].title == "g"


def test_back_while_a_locate_is_pending_drops_that_locate(project):
    env = make(project, per_line={("callers", 3): [call("h", 6)]})
    env.panel.show("a.py", 3, 4)
    env.activate("h")
    env.queue = []
    env.panel.show("a.py", 0, 4)
    env.panel.back()
    env.queue[0]()
    assert env.panel.plan.cards[0].title == "g"


def _window(project):
    from candide.app import build_window
    from candide.core.core import open_workspace

    core = open_workspace(project)
    if core.symbol_graph is None:  # an environment installed before the plugin existed
        symbol_graph_plugin.activate(core)
    return build_window(core)


def _without(node, name):
    if "panels" in node:
        panels = [p for p in node["panels"] if p != name]
        return {**node, "panels": panels, "active": min(node["active"], max(len(panels) - 1, 0))}
    return {**node, "parts": [_without(part, name) for part in node["parts"]]}


def test_a_closed_panel_is_reopened_and_raised(project):
    window = _window(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.layout.value = _without(window.layout.value, "symbol_graph")
            window.layout.closed = ["symbol_graph"]
            app.wait_until(lambda: window.layout.closed == ["symbol_graph"], 5)
            window._post(window._reveal_symbol_graph)
            app.wait_until(lambda: _active(window.layout.value, "symbol_graph"), 5)
            assert "symbol_graph" not in window.layout.closed
    finally:
        window.close()


def test_an_auto_hidden_panel_is_opened_over_the_dock(project):
    window = _window(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.layout.value = _without(window.layout.value, "symbol_graph")
            window.layout.auto_hidden = [{"name": "symbol_graph", "side": "bottom"}]
            app.wait_until(lambda: window.layout.auto_hidden, 5)
            window._post(window._reveal_symbol_graph)
            app.wait_until(lambda: window.layout.auto_open == "symbol_graph", 5)
    finally:
        window.close()


def test_a_layout_saved_before_the_panel_existed_gives_it_the_bottom_group(project):
    import json

    from candide.app import build_window
    from candide.core.core import open_workspace

    (project / ".candide").mkdir()
    old = {
        "panels": ["files", "start"], "active": 0, "vertical": False, "sizes": [], "parts": [],
    }
    (project / ".candide" / "layout.json").write_text(
        json.dumps({"version": 5, "layout": old}), encoding="utf-8"
    )
    core = open_workspace(project)
    if core.symbol_graph is None:
        symbol_graph_plugin.activate(core)
    window = build_window(core)
    try:
        bottom = window.layout.value["parts"][-1]
        assert "symbol_graph" in bottom["panels"]
    finally:
        window.close()


def test_run_output_opens_an_auto_hidden_panel_over_the_dock(project):
    window = _window(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.layout.value = _without(window.layout.value, "build")
            window.layout.auto_hidden = [{"name": "build", "side": "bottom"}]
            app.wait_until(lambda: window.layout.auto_hidden, 5)
            window.core.output.start("b")
            app.wait_until(lambda: window.layout.auto_open == "build", 5)
    finally:
        window.close()


def test_a_symbol_outside_the_project_is_one_external_card_and_nothing_is_held(project, tmp_path_factory):
    outside = tmp_path_factory.mktemp("lib") / "lib.py"
    outside.write_text("def join(): pass\n")
    path = str(outside)
    env = make(project, callers=[call("h", 6)])
    env.provider.definitions = [Location(path, Range(Position(0, 4), Position(0, 8)))]
    env.panel.show("a.py", 3, 4)
    assert env.titles() == ["join"]
    assert env.panel.plan.cards[0].family == "external"
    assert "outside the project" in env.said[-1]
    assert set(env.plugin._holds) <= {"a.py"}


def test_the_card_families_get_their_colours_when_the_panel_is_made(project, monkeypatch):
    import re

    calls = []
    monkeypatch.setattr(prism, "set_family_color", lambda name, dark, light=None: calls.append((name, dark, light)))
    make(project)
    assert {name for name, _, _ in calls} == {
        "function", "method", "class", "external", "unavailable", "more", "folder", "file", "outside",
    }
    assert all(re.fullmatch("#[0-9a-f]{6}", dark) for _, dark, _ in calls)


def test_fit_runs_for_a_new_centre_and_not_for_every_arriving_relation(project):
    env = make(
        project,
        callers=[call("h", 6)],
        callees=[call("f", 0)],
        supertypes=[item("B", 1, "class")],
        subtypes=[item("S", 7, "class")],
    )
    env.panel.show("a.py", 3, 4)
    assert len(env.titles()) == 5
    assert env.spy.calls.count("fit") <= 2


def test_relations_arriving_together_are_drawn_once(project):
    env = make(project, callers=[call("h", 6)], callees=[call("f", 0)], supertypes=[item("B", 1, "class")])
    queue = []
    env.core.set_poster(queue.append)
    env.panel._centre(SymbolNode("g", "function", at("a.py", 3, 4), True), push=True)
    while queue:
        queue.pop(0)()
    assert env.spy.calls.count("clear") == 2
    assert sorted(env.titles()) == ["B", "f", "g", "h"]


def test_the_changes_view_keeps_the_callers_total_and_partial(project):
    many = callers_of(*[(f"c{i}", 10 + i) for i in range(200)])
    env = make(project)
    env.plugin.changes = changes_of(changed("f", 0, callers=many), partial=True)
    env.panel.show_changes()
    assert "+188 more" in env.titles()
    assert "indexing" in env.said[-1]


def test_a_definition_request_that_raises_is_said_not_taken_for_no_symbol(project):
    env = make(project)

    def broken(loc):
        raise RuntimeError("server blew up")

    env.provider.definition_async = broken
    env.panel.show("a.py", 3, 4)
    assert env.said[-1] == "server blew up"


def test_a_server_that_is_not_ready_is_said(project, monkeypatch):
    monkeypatch.setattr(symbol_graph_plugin, "WAIT_SECONDS", 0.05)
    env = make(project)
    env.provider.wait_ready = lambda timeout: False
    env.panel.show("a.py", 3, 4)
    assert "not ready" in env.said[-1]


class FakeModules:
    """A module map plugin: a view per folder, a partial flag, and observers."""

    def __init__(self, views, partial=False):
        self._views = views
        self.partial = partial
        self.observers = []
        self.calls = []

    def view(self, folder):
        self.calls.append(folder)
        return self._views[folder]

    def observe(self, callback):
        self.observers.append(callback)

        def unsubscribe():
            if callback in self.observers:
                self.observers.remove(callback)

        return unsubscribe


def test_module_plan_makes_a_card_per_node_with_their_weights():
    view = FolderView(
        "src",
        (
            Node("src/a.py", "file", 1),
            Node("src/b", "folder", 3),
            Node("/usr/lib/x.py", "outside", 1),
            Node("src", "more", 5, ("src/c", "src/d", "src/e", "src/f", "src/g")),
        ),
        ((0, 1, 2), (1, 2, 1)),
    )
    plan = module_plan(view)
    assert [c.title for c in plan.cards] == ["a.py", "b/", "/usr/lib/x.py", "+5 more"]
    assert [c.family for c in plan.cards] == ["file", "folder", "outside", "more"]
    assert [c.target for c in plan.cards] == list(view.nodes)
    assert [c.tooltip for c in plan.cards] == [
        "src/a.py",
        "src/b · 3 files",
        "/usr/lib/x.py · 1 files",
        "5 files",
    ]
    assert plan.links == ((0, 1), (1, 2))
    assert plan.weights == (2, 1)
    assert plan.pinned == ()


def test_show_modules_draws_the_folder_view_and_says_its_status(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1), Node("b.py", "file", 1)), ((0, 1, 1),))
    env.core.module_map = FakeModules({"": view})
    env.panel.show_modules()
    assert env.titles() == ["a.py", "b.py"]
    assert env.edges() == {("a.py", "b.py")}
    assert env.said[-1] == "Module map: workspace — 2 modules"
    assert env.revealed == [1]


def test_show_modules_normalises_the_folder(project):
    env = make(project)
    fake = FakeModules({"src": FolderView("src", (Node("src/a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.panel.show_modules("./src")
    assert fake.calls == ["src"]
    assert env.titles() == ["a.py"]
    env.panel.show_modules("src/")
    assert fake.calls == ["src", "src"]


def test_showing_the_module_map_lets_go_of_the_held_file(project):
    env = make(project)
    env.panel.show("a.py", 3, 4)
    assert "a.py" in env.plugin._holds
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.panel.show_modules()
    assert "a.py" not in env.plugin._holds


def test_show_modules_while_partial_says_so(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())}, partial=True)
    env.panel.show_modules()
    assert "Reading imports… the map is partial" in env.said
    assert env.said[-1] == "Module map: workspace — 1 modules; reading imports… the map is partial"


def test_activating_a_folder_card_shows_that_folder_and_back_returns(project):
    env = make(project)
    outer = FolderView("", (Node("src", "folder", 1),), ())
    inner = FolderView("src", (Node("src/a.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": outer, "src": inner})
    env.panel.show_modules()
    assert env.titles() == ["src/"]
    env.activate("src/")
    assert env.titles() == ["a.py"]
    assert env.said[-1] == "Module map: src — 1 modules"
    env.panel.back()
    assert env.titles() == ["src/"]
    assert env.said[-1] == "Module map: workspace — 1 modules"


def test_activating_a_file_card_opens_it_at_the_top(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.panel.show_modules()
    env.activate("a.py")
    assert env.opened == [Location("a.py", Range(Position(0, 0), Position(0, 0)))]
    assert env.titles() == ["a.py"]  # the folder view stays


def test_the_more_card_lists_its_folded_paths_and_rows_navigate(project):
    env = make(project)
    (project / "c.py").write_text("y = 1\n", encoding="utf-8")
    view = FolderView("", (Node("a.py", "file", 1), Node("", "more", 3, ("b", "c.py"))), ())
    inner = FolderView("b", (Node("b/1.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": view, "b": inner})
    env.panel.show_modules()
    env.activate("+2 more")
    assert env.listed[-1] is True
    assert [env.more.label(env.more.root_at(i)) for i in range(env.more.root_count())] == ["b", "c.py"]
    env.panel.more_chosen(env.more.root_at(1))  # a file row opens the file
    assert env.opened == [Location("c.py", Range(Position(0, 0), Position(0, 0)))]
    env.panel.more_chosen(env.more.root_at(0))  # a folder row navigates into it
    assert env.titles() == ["1.py"]
    assert env.said[-1] == "Module map: b — 1 modules"


def test_a_failing_module_read_says_so_and_reads_again(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1),), ())
    fake = FakeModules({"": view})
    env.core.module_map = fake
    env.panel.show_modules()
    assert env.titles() == ["a.py"]

    def broken(folder):
        raise ValueError("boom")

    fake.view = broken
    for callback in list(fake.observers):
        callback()
    assert env.said[-1] == "Module map: could not read the map (boom)"
    fake.view = lambda folder: view  # the read must not stay pending forever
    for callback in list(fake.observers):
        callback()
    assert env.titles() == ["a.py"]
    assert env.said[-1] == "Module map: workspace — 1 modules"


def test_show_modules_without_the_plugin_says_it_is_unavailable(project):
    env = make(project)
    env.panel.show_modules()
    assert env.said[-1] == "The module map is not available"
    assert env.titles() == []


def test_a_map_update_redraws_the_shown_folder_without_fitting(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.panel.show_modules()
    env.spy.calls.clear()
    fake._views[""] = FolderView("", (Node("a.py", "file", 1), Node("b.py", "file", 1)), ((0, 1, 1),))
    for callback in list(fake.observers):
        callback()
    assert env.titles() == ["a.py", "b.py"]
    assert "clear" in env.spy.calls
    assert "fit" not in env.spy.calls


def test_show_modules_hides_the_more_list(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.panel.show_modules()
    assert env.listed[-1] is False


def test_a_slow_symbol_lookup_cannot_replace_the_map(project):
    env = make(project, callers=[call("h", 6)])
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.queue = []
    env.panel.show("a.py", 3, 4)  # its locate job is queued
    env.panel.show_modules()
    for job in list(env.queue):
        job()
    assert env.titles() == ["a.py"]


def test_a_pending_module_redraw_does_not_hold_back_symbol_answers(project):
    env = make(project, callers=[call("h", 6)])
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.queue = []
    env.panel.show_modules()
    env.queue[0]()  # the map is drawn
    for callback in list(fake.observers):
        callback()  # the map redraw goes pending, its read stays queued
    env.panel._centre(SymbolNode("g", "function", at("a.py", 3, 4), True), push=True)
    assert "h" in env.titles()  # the symbol answers are not held by the map's redraw
    env.queue[0]()  # the stale map read lands late and must not redraw
    assert env.titles()[0] == "g"


def test_an_observer_update_reads_the_view_on_the_worker(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.queue = []  # spawn records the job instead of running it
    env.panel.show_modules()
    env.queue[0]()
    assert fake.calls == [""]
    for callback in list(fake.observers):
        callback()
    assert fake.calls == [""]  # the observer did not read the view on this thread
    env.spy.calls.clear()
    env.queue[-1]()  # the queued reread, not the first read again
    assert fake.calls == ["", ""]
    assert "clear" in env.spy.calls
    assert "fit" not in env.spy.calls


def test_an_update_during_a_reread_reads_again_once_it_ends(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.queue = []
    env.panel.show_modules()
    env.queue[0]()
    fake.observers[0]()
    fake.observers[0]()  # arrives while the first reread is still out
    assert len(env.queue) == 2
    env.queue[1]()
    assert len(env.queue) == 3  # the second update is not lost


def test_an_update_during_a_failing_reread_reads_again_once_it_ends(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1),), ())
    fake = FakeModules({"": view})
    env.core.module_map = fake
    env.queue = []
    env.panel.show_modules()
    env.queue[0]()

    def broken(folder):
        raise ValueError("boom")

    fake.view = broken
    fake.observers[0]()
    fake.observers[0]()  # arrives while the failing reread is still out
    env.queue[1]()  # the reread fails
    assert len(env.queue) == 3  # the second update is not lost


def test_a_negative_more_row_does_nothing(project):
    env = make(project)
    (project / "c.py").write_text("y = 1\n", encoding="utf-8")
    view = FolderView("", (Node("a.py", "file", 1), Node("", "more", 3, ("b", "c.py"))), ())
    env.core.module_map = FakeModules({"": view})
    env.panel.show_modules()
    env.activate("+2 more")
    env.panel.more_chosen(-1)
    assert env.opened == []


def test_the_status_drops_partial_when_the_scan_ends(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())}, partial=True)
    env.core.module_map = fake
    env.panel.show_modules()
    assert "partial" in env.said[-1]
    fake.partial = False
    fake.observers[0]()
    assert env.said[-1] == "Module map: workspace — 1 modules"


def test_an_observer_fired_after_close_draws_nothing(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.panel.show_modules()
    callback = fake.observers[0]
    env.panel.close()
    env.spy.calls.clear()
    callback()
    assert "clear" not in env.spy.calls


def test_activating_an_outside_file_card_opens_it(project):
    (project / "setup.py").write_text("x = 1\n", encoding="utf-8")
    env = make(project)
    view = FolderView("src", (Node("src/a.py", "file", 1), Node("setup.py", "outside", 1)), ((0, 1, 1),))
    env.core.module_map = FakeModules({"src": view})
    env.panel.show_modules("src")
    env.activate("setup.py")
    assert env.opened == [Location("setup.py", Range(Position(0, 0), Position(0, 0)))]
    assert env.titles() == ["a.py", "setup.py"]  # the folder view stays


def test_activating_an_outside_file_uses_the_disk_not_the_file_list(project, monkeypatch):
    (project / "setup.py").write_text("x = 1\n", encoding="utf-8")
    env = make(project)
    view = FolderView("src", (Node("src/a.py", "file", 1), Node("setup.py", "outside", 1)), ())
    env.core.module_map = FakeModules(
        {"src": view, "setup.py": FolderView("setup.py", (), ())}
    )
    monkeypatch.setattr(env.core.workspace, "files", lambda: [])  # a stale file list
    env.panel.show_modules("src")
    env.activate("setup.py")
    assert env.opened == [Location("setup.py", Range(Position(0, 0), Position(0, 0)))]


def test_activating_an_outside_folder_card_navigates(project):
    env = make(project)
    outer = FolderView("", (Node("src", "folder", 1), Node("lib", "outside", 2)), ((0, 1, 1),))
    inner = FolderView("lib", (Node("lib/x.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": outer, "lib": inner})
    env.panel.show_modules()
    env.activate("lib")
    assert env.titles() == ["x.py"]


def test_a_plan_whose_weights_do_not_match_its_links_fails(project):
    env = make(project)
    plan = Plan(
        (Card("a", "", "file"), Card("b", "", "file"), Card("c", "", "file")),
        ((0, 1), (1, 2)),
        (),
        (1,),  # one weight for two links
    )
    with pytest.raises(ValueError):
        env.panel._draw(plan, fit=False)


def test_module_reads_run_on_their_own_thread_not_the_symbol_pool(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    panel = SymbolGraphPanel(
        env.core,
        env.plugin,
        env.spy,
        caret=lambda: env.caret_at,
        open_at=env.opened.append,
        say=env.said.append,
        show_list=env.listed.append,
        more=env.more,
    )  # no injected spawn: the panel's own executors
    gate = threading.Event()
    panel._spawn(lambda: gate.wait())
    panel._spawn(lambda: gate.wait())  # both symbol-pool threads are busy
    panel.show_modules()
    try:
        deadline = time.monotonic() + 5
        while [c.title for c in panel.plan.cards] != ["a.py"] and time.monotonic() < deadline:
            time.sleep(0.01)
        assert [c.title for c in panel.plan.cards] == ["a.py"]
    finally:
        gate.set()
        panel.close()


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


def shown_of(source, generation=1, path=None, index=0):
    return Shown(parse(source), source, path, index, 1, generation)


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
    assert card_of(plan, "C").emphasis == "muted"
    assert (card_of(plan, "D").family, card_of(plan, "D").emphasis) == ("external", "normal")
    assert card_of(plan, "D").location is None
    assert (card_of(plan, "E").subtitle, card_of(plan, "E").emphasis) == ("", "muted")


def test_diagram_plan_file_anchor_and_members():
    source = 'classDiagram\nclass K {\n  +run()\n}\nclick K "a.py"\n'
    boxes = {"K": Resolution("ok", at("a.py", 0), kind="file")}
    card = card_of(plan_of(source, boxes), "K")
    assert (card.family, card.subtitle, card.lines) == ("file", "a.py", ("+run()",))
    assert card.location == at("a.py", 0)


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


def test_an_ambiguous_boxs_tooltip_lists_the_other_candidates():
    boxes = {"A": Resolution("ambiguous", at("a.py", 2), kind="function", others=(at("b.py", 6), at("c.py", 0)))}
    card = card_of(plan_of("flowchart LR\nA[x]\nclick A \"#f\"\n", boxes), "A")
    assert card.tooltip == "#f\nalso: b.py:7, c.py:1"


REPORT = {"broken": [], "ambiguous": [], "unconfirmed": [], "unknown": [], "unanchored": [], "unchecked": []}


def test_the_summary_counts_what_is_wrong_and_what_is_not_checked():
    report = {**REPORT, "broken": [1, 2], "unconfirmed": [1], "unchecked": [1], "unanchored": [1, 2, 3]}
    assert diagram_summary(report, 10, 10, partial=False) == (
        "Diagram: 2 broken, 1 unconfirmed, 1 not checked, 3 not anchored"
    )


def test_the_summary_says_all_checked_only_when_nothing_is_left():
    assert diagram_summary(REPORT, 5, 5, partial=False) == "Diagram: all checked"
    assert diagram_summary(REPORT, 5, 5, partial=True) == "Diagram: nothing wrong so far; still indexing"
    assert diagram_summary({**REPORT, "broken": [1]}, 5, 5, partial=True) == "Diagram: 1 broken; still indexing"


def test_the_summary_counts_the_answers_while_checks_run():
    assert diagram_summary(REPORT, 3, 7, partial=True) == "Diagram: checking… 3/7"


class FakeDiagrams:
    def __init__(self, shown=None, boxes=None, arrows=None):
        self.shown, self._boxes, self._arrows = shown, boxes or {}, arrows or {}
        self.observers, self.selected, self.shows = [], [], []
        self.fail = None

    def current(self):
        return self.shown

    def boxes(self):
        return self._boxes

    def arrows(self):
        return self._arrows

    def observe(self, callback):
        self.observers.append(callback)
        return lambda: self.observers.remove(callback)

    def select(self, kind, key):
        self.selected.append((kind, key))
        self.fire()

    def check(self, wait_seconds=0):
        return {**REPORT, "partial": self.partial}

    partial = False

    def failure(self):
        return {"status": "error", "errors": [{"line": 1, "message": self.fail}]}

    def show(self, source):
        self.shows.append(("show", source))
        if self.fail:
            return self.failure()
        self.arrive(shown_of(source, self.shown.generation + 1))
        return {"status": "ok"}

    def show_file(self, path, index=0):
        self.shows.append(("show_file", path, index))
        if self.fail:
            return self.failure()
        self.arrive(shown_of(self.shown.source, self.shown.generation + 1, path, index))
        return {"status": "ok"}

    def arrive(self, shown):
        self.shown = shown
        self.fire()

    def fire(self):
        for callback in list(self.observers):
            callback()


class Recorder:
    """A diagram that records the drawing calls and hands out ids."""

    def __init__(self):
        self.calls, self.callbacks, self._next = [], {}, 0

    def _id(self):
        self._next += 1
        return self._next

    def on_click(self, callback):
        self.callbacks["click"] = callback

    def on_activate(self, callback):
        self.callbacks["activate"] = callback

    def on_link_click(self, callback):
        self.callbacks["link"] = callback

    def add_group(self, title, parent=0):
        self.calls.append(("add_group", title, parent))
        return self._id()

    def add(self, **fields):
        self.calls.append(("add", fields))
        return self._id()

    def connect(self, from_, to, label="", style="solid", head="arrow", emphasis="normal"):
        self.calls.append(("connect", from_, to, label, style, head, emphasis))
        return self._id()

    def __getattr__(self, name):
        return lambda *args, **more: self.calls.append((name, args, more))

    def named(self, name):
        return [c for c in self.calls if c[0] == name]


def diagram_env(project, source=FLOW, boxes=None, arrows=None):
    plugin = FakeDiagrams(shown_of(source), boxes, arrows)
    recorder = Recorder()
    env = make_env(project, plugin, recorder)
    return env, plugin, recorder


def make_env(project, plugin, recorder):
    return Env(project, Provider([]), diagrams=plugin, diagram=recorder)


def test_show_diagram_draws_groups_cards_and_links(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    assert recorder.named("add_group") == [("add_group", "Outer", 0), ("add_group", "Inner", 1)]
    assert len(recorder.named("add")) == 3
    connects = recorder.named("connect")
    assert len(connects) == 2 and {(c[1], c[2]) for c in connects} == {(connects[0][1], connects[0][2])}
    names = [c[0] for c in recorder.calls]
    assert names.index("set_direction") < names.index("tidy")
    assert ("set_direction", ("left_to_right",), {}) in recorder.calls
    assert names.count("fit") == 1


def test_clicks_select_by_mermaid_id(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    card_id = env.panel.diagram_card_id("A")
    env.panel.clicked(card_id)
    assert plugin.selected == [("box", "A")]
    first_link = env.panel.diagram_link_ids()[0]
    recorder.callbacks["link"](first_link)
    assert plugin.selected[-1] == ("arrow", ("A", "C", 0))


def test_double_click_opens_the_code(project):
    env, plugin, recorder = diagram_env(
        project, "flowchart LR\nA[a]\nF[f]\nU[u]\nclick A \"a.py#f\"\nclick F \"a.py\"\n",
        boxes={
            "A": found(line=2),
            "F": Resolution("ok", at("a.py", 0), kind="file"),
            "U": Resolution("unanchored"),
        },
    )
    env.panel.show_diagram()
    for box in ("A", "F", "U"):
        env.panel.activated(env.panel.diagram_card_id(box))
    assert env.opened == [at("a.py", 2), at("a.py", 0)]


def test_results_redraw_without_refitting(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    queue = []
    env.core.set_poster(queue.append)
    plugin._boxes = {"A": found()}
    plugin.fire()
    plugin.fire()
    assert len(queue) == 1
    queue.pop()()
    assert len(recorder.named("clear")) == 2
    assert len(recorder.named("fit")) == 1


def test_back_returns_to_the_symbol_graph_and_forward_reshows_the_diagram(project):
    plugin = FakeDiagrams(shown_of(FLOW))
    env = make(project, diagrams=plugin)
    env.panel.show("a.py", 3, 4)
    env.panel.show_diagram()
    assert [kind for kind, _ in env.panel._history] == ["centre", "diagram"]
    env.panel.back()
    assert "g" in env.titles()
    env.panel.forward()
    assert plugin.shows == [("show", FLOW)]
    assert [kind for kind, _ in env.panel._history] == ["centre", "diagram"]
    assert env.panel._history[1][1].generation == 2


def test_forward_reshows_a_file_diagram_with_its_path_and_index(project):
    plugin = FakeDiagrams(shown_of(FLOW, 1, "docs/x.md", 2))
    env = make(project, diagrams=plugin)
    env.panel.show("a.py", 3, 4)
    env.panel.show_diagram()
    env.panel.back()
    env.panel.forward()
    assert plugin.shows == [("show_file", "docs/x.md", 2)]


def test_a_new_diagram_from_outside_pushes_and_reveals(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    plugin.arrive(shown_of(FLOW, 2))
    assert len(env.panel._history) == 2 and env.revealed
    assert len(recorder.named("fit")) == 2


def test_results_do_not_redraw_over_the_symbol_graph(project):
    plugin = FakeDiagrams(shown_of(FLOW))
    env = make(project, diagrams=plugin)
    env.panel.show("a.py", 3, 4)
    env.panel.show_diagram()
    env.panel.back()
    clears = env.spy.calls.count("clear")
    plugin.fire()
    assert env.spy.calls.count("clear") == clears


def test_the_symbol_view_sets_the_direction_back_before_tidy(project):
    plugin = FakeDiagrams(shown_of("flowchart TD\nA[a]\n"))
    recorder = Recorder()
    env = make_env(project, plugin, recorder)
    env.panel.show_diagram()
    assert ("set_direction", ("top_to_bottom",), {}) in recorder.calls
    recorder.calls.clear()
    env.panel._centre(SymbolNode("g", "function", at("a.py", 3, 4), True), push=True)
    names = [c[0] for c in recorder.calls]
    assert recorder.calls[names.index("set_direction")] == ("set_direction", ("left_to_right",), {})
    assert names.index("set_direction") < names.index("tidy")


def test_a_click_does_not_redraw_the_unchanged_diagram(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    env.panel.clicked(env.panel.diagram_card_id("A"))
    assert plugin.selected == [("box", "A")]
    assert len(recorder.named("clear")) == 1 and len(recorder.named("tidy")) == 1


def two_diagrams(project):
    plugin = FakeDiagrams(shown_of(FLOW))
    env = make(project, diagrams=plugin)
    env.panel.show("a.py", 3, 4)
    env.panel.show_diagram()
    plugin.arrive(shown_of(FLOW, 2))
    return env, plugin


def test_a_replacement_arriving_after_the_user_moved_on_is_ignored(project):
    env, plugin = two_diagrams(project)
    queue = []
    env.core.set_poster(queue.append)
    env.panel.back()
    env.panel.back()
    while queue:
        queue.pop(0)()
    assert [e[1].generation for e in env.panel._history[1:]] == [1, 2]
    assert env.panel._at == 0 and env.panel._node is not None


def test_a_failed_reshow_keeps_the_previous_position(project):
    plugin = FakeDiagrams(shown_of(FLOW))
    env = make(project, diagrams=plugin)
    env.panel.show("a.py", 3, 4)
    env.panel.show_diagram()
    env.panel.back()
    plugin.fail = "no such block"
    env.panel.forward()
    assert env.panel._at == 0
    assert env.said[-1] == "no such block"
    plugin.fire()
    assert env.panel._node is not None


def test_showing_the_same_diagram_twice_adds_one_entry(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    env.panel.show_diagram()
    assert len(env.panel._history) == 1


def test_a_closed_panel_ignores_diagram_notifications(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.close()
    assert plugin.observers == []
    plugin.arrive(shown_of(FLOW, 2))
    assert recorder.named("clear") == []


def test_drawing_a_diagram_says_how_the_checks_stand(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    assert env.said[-1] == "Diagram: checking… 0/5"
    plugin._boxes = {b: Resolution("unanchored") for b in "ABC"}
    plugin._arrows = {("A", "C", 0): ArrowCheck("confirmed"), ("A", "C", 1): ArrowCheck("confirmed")}
    plugin.fire()
    env.panel._diagrams_changed()
    assert env.said[-1] == "Diagram: all checked"
    plugin.partial = True
    plugin.fire()
    env.panel._diagrams_changed()
    assert env.said[-1] == "Diagram: nothing wrong so far; still indexing"


def test_a_recheck_of_the_diagram_on_show_pushes_no_history_entry(project):
    env, plugin, recorder = diagram_env(project)
    env.panel.show_diagram()
    plugin.arrive(dataclasses.replace(plugin.shown, run=plugin.shown.run + 1))
    assert len(env.panel._history) == 1
