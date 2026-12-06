from concurrent.futures import Future

import pytest

prism = pytest.importorskip("prism")

from candide.core.code_model import Call, CodeModel, HierarchyItem, Symbol, Unavailable
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import symbol_graph as symbol_graph_plugin
from candide.plugins.symbol_graph import SymbolGraphPlugin
from candide.ui.context_menus import editor_items
from candide.ui.symbol_graph_panel import MoreSource, SymbolGraphPanel, register_commands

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


class Code:
    def __init__(self):
        self.text = None
        self.language = None
        self.caret = None

    def set_text(self, text, markdown=False):
        self.text = text

    def set_language(self, language):
        self.language = language

    def set_caret(self, block, byte, extend=False):
        self.caret = (block, byte)


class Env:
    def __init__(self, root, provider):
        workspace = Workspace(root)
        languages = Languages.load_builtin()
        documents = Documents(languages, workspace)
        self.core = Core(
            workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
        )
        self.core.code_model.add_provider("python", provider)
        self.plugin = SymbolGraphPlugin(self.core, None)
        self.provider = provider
        self.said, self.opened, self.listed = [], [], []
        self.code, self.more = Code(), MoreSource()
        self.caret_at = at("a.py", 3, 4)
        self.diagram = prism.Diagram()
        self.panel = SymbolGraphPanel(
            self.core,
            self.plugin,
            self.diagram,
            caret=lambda: self.caret_at,
            open_at=self.opened.append,
            language_of=lambda path: "python",
            say=self.said.append,
            code=self.code,
            show_list=self.listed.append,
            more=self.more,
            spawn=lambda work: work(),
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


def make(project, per_line=None, **answers):
    symbols = [
        Symbol("f", "function", at("a.py", 0, 4)),
        Symbol("g", "function", at("a.py", 3, 4)),
        Symbol("h", "function", at("a.py", 6, 4)),
    ]
    provider = Provider(symbols)
    provider.answers.update(answers)
    provider.answers.update(per_line or {})
    return Env(project, provider)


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
    assert env.edges() == {("Base", "g"), ("g", "Sub")}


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


def test_clicking_a_card_shows_its_code_at_its_line(project):
    env = make(project, callers=[call("h", 6)])
    env.panel.show("a.py", 3, 4)
    env.click("h")
    assert env.code.text == SOURCE
    assert env.code.caret == (6, 0)
    assert env.listed[-1] is False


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


def changed(name, line, deleted=False, callers=()):
    return {
        "name": name,
        "kind": "function",
        "path": "a.py",
        "line": None if deleted else line,
        "character": None if deleted else 4,
        "in_project": True,
        "relation": "changed",
        "deleted": deleted,
        "callers": {"status": "ok", "items": [dict(c, relation="callers") for c in callers]},
    }


def caller_entry(name, line):
    return {"name": name, "kind": "function", "path": "a.py", "line": line, "character": 4, "in_project": True}


def test_show_changes_pins_the_changed_symbols_with_callers_on_their_left(project):
    env = make(project)
    result = {
        "status": "ok",
        "items": [
            changed("f", 0, callers=[caller_entry("g", 3)]),
            changed("g", 3, callers=[caller_entry("h", 6)]),
            changed("old", 0, deleted=True),
        ],
    }
    env.plugin.changed_symbols = lambda ref="", limit=50: result
    env.panel.show_changes("HEAD~1")
    assert env.titles() == ["f", "g", "h"]
    assert env.edges() == {("g", "f"), ("h", "g")}
    assert env.panel.plan.pinned == (0, 1)
    assert "old" in env.said[-1] and "deleted" in env.said[-1]


def test_show_changes_when_unavailable_says_why(project):
    env = make(project)
    env.plugin.changed_symbols = lambda ref="", limit=50: {"status": "unavailable", "reason": "no git repository", "items": []}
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
    assert {"graph.show_symbol", "graph.show", "graph.show_changes", "graph.back", "graph.forward"} <= names
    env.core.commands.run("graph.show", path="a.py", line=3, character=4)
    assert env.titles() == ["g"]


def test_the_window_has_the_panel_and_builds_it(project):
    from candide.app import build_window
    from candide.core.core import open_workspace

    core = open_workspace(project)
    if core.symbol_graph is None:  # an environment installed before the plugin existed
        symbol_graph_plugin.activate(core)
    window = build_window(core)
    try:
        assert "symbol_graph" in [name for name, _title, _build in window.core.panels.entries()]
        with prism.headless(window, timeout=10) as app:
            window._symbols.show_symbol()
            app.wait_until(lambda: window.status.value != "", 5)
    finally:
        window.close()
