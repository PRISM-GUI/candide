import concurrent.futures
import subprocess
import threading

import pytest

from candide.core.code_model import Call, CodeModel, HierarchyItem, Symbol, Unavailable
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins import symbol_graph
from candide.plugins.git import Git
from candide.plugins.symbol_graph import SymbolGraphPlugin, build_dirs, file_stamp

COMMANDS = ("callers", "callees", "supertypes", "subtypes", "members")


def span(line, end=None, character=0):
    return Range(Position(line, character), Position(line if end is None else end, 1))


def done(value=None, error=None):
    future = concurrent.futures.Future()
    if error:
        future.set_exception(error)
    else:
        future.set_result(value)
    return future


def hierarchy_item(name, path, line):
    return HierarchyItem(name, "function", Location(path, span(line)))


class FakeProvider:
    def __init__(self, definitions=None, calls=(), symbols=None, error=None):
        self.definitions = definitions
        self.calls = list(calls)
        self.symbols = (
            [Symbol("f", "function", Location("a.py", span(0, character=4)))]
            if symbols is None
            else list(symbols)
        )
        self.error = error
        self.asked = 0
        self.caller_asks = 0
        self.hang = False
        self.ready = True
        self.indexing = False

    def wait_ready(self, timeout):
        return self.ready

    def definition_async(self, loc):
        found = self.definitions if self.definitions is not None else [loc]
        return done(found)

    def incoming_calls_async(self, loc):
        self.asked += 1
        self.caller_asks += 1
        self.seen = getattr(self, "seen", []) + [loc]
        if self.hang:
            return concurrent.futures.Future()
        return done(self.calls, self.error)

    outgoing_calls_async = incoming_calls_async

    def supertypes_async(self, loc):
        self.asked += 1
        return done([c.item for c in self.calls], self.error)

    subtypes_async = supertypes_async

    def document_symbols_async(self, path):
        self.asked += 1
        return done(self.symbols, self.error)


def make_core(root, provider):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace)
    core = Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )
    core.code_model.add_provider("python", provider)
    return core


def make(root, provider, git=None):
    core = make_core(root, provider)
    core.symbol_graph = SymbolGraphPlugin(core, git)
    return core


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    pass\n\ndef g():\n    f()\n")
    return tmp_path


def run(core, name, **args):
    return core.commands.run(name, **{"path": "a.py", "line": 0, "character": 4, **args})


def test_every_command_is_registered_and_not_mutating(project):
    core = make(project, FakeProvider())
    infos = {info.name: info for info in core.commands.list()}
    for name in (*(f"graph.{c}" for c in COMMANDS), "graph.changed_symbols"):
        assert not infos[name].mutating
    assert "0-based" in infos["graph.callers"].doc


def test_callers_have_the_result_shape(project):
    calls = [Call(hierarchy_item("g", "a.py", 3), (span(4, character=4),))]
    core = make(project, FakeProvider(calls=calls))
    result = run(core, "graph.callers")
    assert result["status"] == "ok"
    assert result["partial"] is False
    assert result["total"] == 1
    assert result["items"] == [
        {
            "name": "g",
            "kind": "function",
            "path": "a.py",
            "line": 3,
            "character": 0,
            "in_project": True,
            "relation": "callers",
            "call_sites": [{"line": 4, "character": 4}],
        }
    ]


@pytest.mark.parametrize("command", COMMANDS[:4])
def test_each_relation_command_answers(project, command):
    calls = [Call(hierarchy_item("g", "a.py", 3), ())]
    core = make(project, FakeProvider(calls=calls))
    result = run(core, f"graph.{command}")
    assert (result["status"], result["items"][0]["relation"]) == ("ok", command)


def test_members_come_from_the_document_symbols(project):
    symbols = [
        Symbol("C", "class", Location("a.py", span(0, character=6))),
        Symbol("m", "method", Location("a.py", span(1)), container="C"),
    ]
    core = make(project, FakeProvider(symbols=symbols))
    result = run(core, "graph.members", character=6)
    assert [i["name"] for i in result["items"]] == ["m"]


def test_limit_cuts_the_items_but_total_keeps_the_count(project):
    calls = [Call(hierarchy_item(f"c{i}", "a.py", i), ()) for i in range(5)]
    core = make(project, FakeProvider(calls=calls))
    result = run(core, "graph.callers", limit=2)
    assert (len(result["items"]), result["total"]) == (2, 5)


def test_no_symbol_at_the_position_is_unavailable_with_a_reason(project):
    core = make(project, FakeProvider(definitions=[]))
    result = run(core, "graph.callers", line=1, character=2)
    assert result["status"] == "unavailable"
    assert result["reason"] == "no symbol at a.py:1:2"
    assert result["items"] == []


def test_the_position_resolves_through_definition(project):
    target = Location("a.py", span(0, character=4))
    provider = FakeProvider(definitions=[target], calls=[Call(hierarchy_item("g", "a.py", 3), ())])
    seen = []
    provider.incoming_calls_async = lambda loc: seen.append(loc) or done(provider.calls)
    core = make(project, provider)
    run(core, "graph.callers", line=4, character=4)
    assert seen == [target]


def test_a_refusing_server_is_unavailable_not_empty(project):
    core = make(project, FakeProvider(error=Unavailable("no type hierarchy")))
    result = run(core, "graph.supertypes")
    assert (result["status"], result["reason"]) == ("unavailable", "no type hierarchy")


def test_a_server_that_does_not_start_in_time_is_unavailable(project, monkeypatch):
    monkeypatch.setattr(symbol_graph, "WAIT_SECONDS", 0.05)
    provider = FakeProvider()
    provider.ready = False
    core = make(project, provider)
    result = run(core, "graph.callers")
    assert result["status"] == "unavailable"
    assert "did not start" in result["reason"]


def test_a_file_without_a_server_is_unavailable(project):
    (project / "notes.txt").write_text("x\n")
    core = make(project, FakeProvider())
    result = run(core, "graph.callers", path="notes.txt")
    assert (result["status"], result["reason"]) == (
        "unavailable",
        "no language server for notes.txt",
    )


def test_indexing_makes_the_answer_partial(project):
    provider = FakeProvider(calls=[Call(hierarchy_item("g", "a.py", 3), ())])
    provider.indexing = True
    core = make(project, provider)
    assert run(core, "graph.callers")["partial"] is True


def test_the_document_the_command_opened_is_closed_again(project):
    core = make(project, FakeProvider())
    run(core, "graph.callers")
    assert core.documents.get("a.py") is None


def test_a_document_the_user_has_open_stays_open(project):
    core = make(project, FakeProvider())
    core.documents.open("a.py")
    run(core, "graph.callers")
    assert core.documents.get("a.py") is not None


def test_an_absolute_path_works(project):
    core = make(project, FakeProvider())
    assert run(core, "graph.callers", path=str(project / "a.py"))["status"] == "ok"


def test_a_saved_file_drops_its_cached_answers(project):
    provider = FakeProvider(calls=[Call(hierarchy_item("g", "a.py", 3), ())])
    core = make(project, provider)
    run(core, "graph.callers")
    run(core, "graph.callers")
    assert provider.caller_asks == 1
    for observer in list(core.workspace._observers):
        observer({"a.py"})
    run(core, "graph.callers")
    assert provider.caller_asks == 2


def test_an_edited_file_drops_its_cached_answers(project):
    provider = FakeProvider(calls=[Call(hierarchy_item("g", "a.py", 3), ())])
    core = make(project, provider)
    core.documents.open("a.py")
    run(core, "graph.callers")
    core.documents.change("a.py", "def f():\n    return 1\n")
    run(core, "graph.callers")
    assert provider.caller_asks == 2


def test_in_project_uses_the_workspace_root_for_relative_paths(project):
    core = make(project, FakeProvider(calls=[Call(hierarchy_item("g", "a.py", 3), ())]))
    assert run(core, "graph.callers")["items"][0]["in_project"] is True


def test_the_stamp_is_the_document_version_or_the_file_signature(project):
    core = make(project, FakeProvider())
    on_disk = file_stamp(core, "a.py")
    assert on_disk == file_stamp(core, "a.py")
    core.documents.open("a.py")
    opened = file_stamp(core, "a.py")
    core.documents.change("a.py", "x\n")
    assert file_stamp(core, "a.py") != opened
    assert opened != on_disk


def test_the_stamp_of_a_missing_file_never_matches(project):
    core = make(project, FakeProvider())
    assert file_stamp(core, "gone.py") != file_stamp(core, "gone.py")


def test_build_dirs_are_the_active_folder_and_the_builddirs_under_the_root(project):
    (project / "builddir").mkdir()
    (project / "builddir-arm").mkdir()
    (project / "src").mkdir()
    core = make(project, FakeProvider())
    elsewhere = project.parent / "elsewhere"
    core.workspace.set_active_build(BuildFolder(elsewhere, "e", None, []))
    assert build_dirs(core) == [elsewhere, project / "builddir", project / "builddir-arm"]


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def repo(root, text):
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "a.py").write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")


def test_changed_symbols_lists_changed_and_deleted_definitions_with_callers(tmp_path):
    repo(tmp_path, "def f():\n    pass\n\ndef gone():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n\n")
    symbols = [Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1))]
    provider = FakeProvider(
        symbols=symbols, calls=[Call(hierarchy_item("g", "a.py", 3), ())]
    )
    core = make(tmp_path, provider, Git(tmp_path))
    result = core.commands.run("graph.changed_symbols")
    assert result["status"] == "ok"
    by_name = {item["name"]: item for item in result["items"]}
    assert by_name["f"]["deleted"] is False
    assert [c["name"] for c in by_name["f"]["callers"]["items"]] == ["g"]
    assert by_name["gone"]["deleted"] is True
    assert by_name["gone"]["callers"]["status"] == "unavailable"


def test_changed_symbols_limits_its_items_and_their_callers(tmp_path):
    repo(tmp_path, "def f():\n    pass\n\ndef h():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n\ndef h():\n    return 2\n")
    symbols = [
        Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1)),
        Symbol("h", "function", Location("a.py", span(3, character=4)), extent=span(3, 4)),
    ]
    calls = [Call(hierarchy_item(f"c{i}", "a.py", i), ()) for i in range(3)]
    core = make(tmp_path, FakeProvider(symbols=symbols, calls=calls), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols", limit=1)
    assert (len(result["items"]), result["total"]) == (1, 2)
    assert (len(result["items"][0]["callers"]["items"]), result["items"][0]["callers"]["total"]) == (1, 3)


def test_changed_symbols_of_a_commit(tmp_path):
    repo(tmp_path, "def f():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    _git(tmp_path, "commit", "-am", "second")
    symbols = [Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1))]
    core = make(tmp_path, FakeProvider(symbols=symbols), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols", ref="HEAD")
    assert [i["name"] for i in result["items"]] == ["f"]


def test_changed_symbols_refuses_an_option_as_a_ref(tmp_path):
    repo(tmp_path, "x = 1\n")
    core = make(tmp_path, FakeProvider(), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols", ref="--output=x")
    assert result["status"] == "unavailable"
    assert not (tmp_path / "x").exists()


def test_changed_symbols_without_git_is_unavailable(project):
    core = make(project, FakeProvider(), None)
    assert core.commands.run("graph.changed_symbols")["status"] == "unavailable"


def test_changed_symbols_skips_files_without_a_server(tmp_path):
    repo(tmp_path, "x = 1\n")
    (tmp_path / "notes.txt").write_text("hello\n")
    core = make(tmp_path, FakeProvider(), Git(tmp_path))
    assert core.commands.run("graph.changed_symbols")["items"] == []


def test_an_answer_given_while_indexing_is_partial_and_not_cached_as_complete(project):
    provider = FakeProvider(calls=[Call(hierarchy_item("g", "a.py", 3), ())])
    provider.indexing = True
    core = make(project, provider)
    assert run(core, "graph.callers")["partial"] is True
    provider.indexing = False
    again = run(core, "graph.callers")
    assert (provider.caller_asks, again["partial"]) == (2, False)
    run(core, "graph.callers")
    assert provider.caller_asks == 2


def test_called_on_the_ui_thread_it_does_not_wait_for_itself(project):
    core = make(project, FakeProvider())
    core.set_poster(lambda call: None)
    core.on_ui_thread = lambda: True
    assert run(core, "graph.callers")["status"] == "ok"


def test_a_timed_out_open_closes_the_document_when_it_finally_runs(project, monkeypatch):
    monkeypatch.setattr(symbol_graph, "WAIT_SECONDS", 0.05)
    core = make(project, FakeProvider())
    queued = []
    core.set_poster(queued.append)
    core.on_ui_thread = lambda: False
    assert run(core, "graph.callers")["status"] == "unavailable"
    for call in queued:
        call()
    assert core.documents.get("a.py") is None


def test_a_negative_or_huge_limit_is_clamped(project):
    calls = [Call(hierarchy_item(f"c{i}", "a.py", i), ()) for i in range(3)]
    core = make(project, FakeProvider(calls=calls))
    negative = run(core, "graph.callers", limit=-1)
    assert (negative["items"], negative["total"]) == ([], 3)
    assert len(run(core, "graph.callers", limit=10**9)["items"]) == 3


def test_a_path_with_dots_is_normalised_against_the_root(project):
    (project / "src").mkdir()
    provider = FakeProvider()
    core = make(project, provider)
    run(core, "graph.callers", path="src/../a.py")
    assert [loc.path for loc in provider.seen] == ["a.py"]


def test_a_negative_position_is_no_symbol(project):
    core = make(project, FakeProvider())
    result = run(core, "graph.callers", line=-1)
    assert (result["status"], result["reason"]) == ("unavailable", "no symbol at a.py:-1:4")


def test_an_unexpected_server_error_is_unavailable_with_a_reason(project):
    class Broken(FakeProvider):
        def definition_async(self, loc):
            raise RuntimeError("server blew up")

    result = run(make(project, Broken()), "graph.callers")
    assert (result["status"], result["reason"]) == ("unavailable", "server blew up")


def test_a_server_that_never_answers_gives_a_readable_timeout(project, monkeypatch):
    monkeypatch.setattr(symbol_graph, "WAIT_SECONDS", 0.05)
    provider = FakeProvider()
    provider.hang = True
    result = run(make(project, provider), "graph.callers")
    assert result["reason"] == "the language server did not answer in 0.05 s"


def test_changed_symbols_asks_for_callers_only_of_the_listed_items(tmp_path):
    repo(tmp_path, "def f():\n    pass\n\ndef h():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n\ndef h():\n    return 2\n")
    symbols = [
        Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1)),
        Symbol("h", "function", Location("a.py", span(3, character=4)), extent=span(3, 4)),
    ]
    provider = FakeProvider(symbols=symbols)
    core = make(tmp_path, provider, Git(tmp_path))
    core.commands.run("graph.changed_symbols", limit=1)
    assert provider.caller_asks == 1


def test_a_document_the_user_opens_meanwhile_is_not_closed_by_the_plugin(project):
    core = make(project, FakeProvider())
    events = []
    core.documents.observe(lambda event, document: events.append(event))
    core.symbol_graph.hold("a.py")
    core.documents.open("a.py")
    core.symbol_graph.drop("a.py")
    assert core.documents.get("a.py") is not None
    assert "close" not in events
    core.documents.change("a.py", "x = 1\n")


def test_a_document_only_the_plugin_opened_is_closed_on_drop(project):
    core = make(project, FakeProvider())
    core.symbol_graph.hold("a.py")
    assert core.documents.get("a.py") is not None
    core.symbol_graph.drop("a.py")
    assert core.documents.get("a.py") is None


def test_holding_a_path_outside_the_workspace_raises_and_leaves_no_hold(project, tmp_path_factory):
    outside = tmp_path_factory.mktemp("lib") / "x.py"
    outside.write_text("def x(): pass\n")
    core = make(project, FakeProvider())
    with pytest.raises(ValueError):
        core.symbol_graph.hold(str(outside))
    assert core.symbol_graph._holds == {}
    core.symbol_graph.hold("a.py")
    core.symbol_graph.drop("a.py")
    assert core.documents.get("a.py") is None


def test_changed_symbols_of_an_unknown_ref_is_unavailable_with_git_s_reason(tmp_path):
    repo(tmp_path, "def f():\n    pass\n")
    core = make(tmp_path, FakeProvider(), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols", ref="nosuchref")
    assert result["status"] == "unavailable"
    assert "nosuchref" in result["reason"]


def test_changed_symbols_with_a_file_named_head_is_still_ok(tmp_path):
    repo(tmp_path, "def f():\n    pass\n")
    (tmp_path / "HEAD").write_text("x\n")
    _git(tmp_path, "add", "HEAD")
    _git(tmp_path, "commit", "-m", "head")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    symbols = [Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1))]
    core = make(tmp_path, FakeProvider(symbols=symbols), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols")
    assert (result["status"], [i["name"] for i in result["items"]]) == ("ok", ["f"])


def test_changed_symbols_over_budget_returns_what_it_has_as_partial(tmp_path, monkeypatch):
    repo(tmp_path, "def f():\n    pass\n")
    (tmp_path / "b.py").write_text("def f():\n    pass\n")
    _git(tmp_path, "add", "b.py")
    _git(tmp_path, "commit", "-m", "b")
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("def f():\n    return 1\n")
    symbols = [Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1))]

    spent = threading.Event()

    class Slow(FakeProvider):
        def document_symbols_async(self, path):
            spent.set()  # the first file's answer uses up the budget
            return super().document_symbols_async(path)

    # the budget runs out by what happens, not by the clock: a busy computer took it before the first file
    monkeypatch.setattr(symbol_graph, "_timer", lambda seconds: lambda: 0.0 if spent.is_set() else seconds)
    core = make(tmp_path, Slow(symbols=symbols), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols")
    assert (result["status"], result["partial"], result["total"]) == ("ok", True, 1)


def test_a_word_after_a_letter_of_two_units_is_the_whole_word(tmp_path):
    line = 'x = "\U0001F600"; pass'
    (tmp_path / "a.py").write_text(line + "\n")
    core = make(tmp_path, FakeProvider(symbols=[]))
    result = core.commands.run("graph.callers", path="a.py", line=0, character=line.index("pass") + 1)
    assert result["reason"] == "not a function, method or class: pass"


@pytest.mark.parametrize("kind", ["variable", "parameter"])
def test_a_position_that_is_not_a_callable_or_type_is_unavailable(project, kind):
    symbols = [Symbol("x", kind, Location("a.py", span(1, character=4)))]
    core = make(project, FakeProvider(symbols=symbols))
    for command in COMMANDS:
        result = run(core, f"graph.{command}", line=1, character=4)
        assert (result["status"], result["reason"]) == (
            "unavailable",
            "not a function, method or class: pass",
        )


def test_a_position_with_no_symbol_at_all_is_unavailable_too(project):
    core = make(project, FakeProvider(symbols=[]))
    result = run(core, "graph.callers")
    assert result["status"] == "unavailable"
    assert result["reason"].startswith("not a function, method or class")


def test_the_callers_of_each_changed_symbol_are_capped_at_fifty(tmp_path):
    repo(tmp_path, "def f():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    symbols = [Symbol("f", "function", Location("a.py", span(0, character=4)), extent=span(0, 1))]
    calls = [Call(hierarchy_item(f"c{i}", "a.py", i), ()) for i in range(60)]
    core = make(tmp_path, FakeProvider(symbols=symbols, calls=calls), Git(tmp_path))
    callers = core.commands.run("graph.changed_symbols", limit=1000)["items"][0]["callers"]
    assert (len(callers["items"]), callers["total"]) == (50, 60)


def test_a_revision_range_is_unavailable_with_a_reason(tmp_path):
    repo(tmp_path, "x = 1\n")
    core = make(tmp_path, FakeProvider(), Git(tmp_path))
    result = core.commands.run("graph.changed_symbols", ref="HEAD~1..HEAD")
    assert (result["status"], "range" in result["reason"]) == ("unavailable", True)


def test_a_path_with_a_nul_byte_is_unavailable(project):
    core = make(project, FakeProvider())
    assert run(core, "graph.callers", path="a\0.py")["status"] == "unavailable"


def test_a_folder_trusted_after_start_up_gets_git(tmp_path):
    from candide.core.trust import Trust

    repo(tmp_path, "def f():\n    pass\n")
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    core = make_core(tmp_path, FakeProvider())
    symbol_graph.activate(core)
    assert core.commands.run("graph.changed_symbols")["reason"] == "no git repository"
    Trust().trust(tmp_path)
    assert core.commands.run("graph.changed_symbols")["reason"] != "no git repository"
