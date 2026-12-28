import importlib.metadata
import queue
import time

import pytest

from candide.core import server_choice
from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Fact, Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins.python_lang import _settings, activate

BAD = "x: int = nowhere\n"
GOOD = "x: int = 1\n"
DEFS = "def f():\n    return 1\n\nf()\n"


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


@pytest.fixture
def core(tmp_path):
    instance = _core(tmp_path)
    teardown = activate(instance)
    yield instance, teardown
    teardown()


def _wait(predicate, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    return None


@pytest.mark.timeout(60)
def test_opening_a_file_fills_diagnostic_facts(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)

    core.documents.open("a.py")

    facts = _wait(lambda: core.facts.of("a.py", "diagnostic"))
    assert facts, "no diagnostics"
    fact = facts[0]
    assert fact.source == "lsp:python"
    assert fact.version == 0
    assert fact.data["severity"] == "error" and fact.data["code"]
    assert fact.location.path == "a.py"
    assert fact.location.range.start.line == 0


@pytest.mark.timeout(60)
def test_an_edit_replaces_them_with_the_new_versions(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)
    core.documents.open("a.py")
    assert _wait(lambda: core.facts.of("a.py", "diagnostic"))

    core.documents.change("a.py", GOOD)

    assert _wait(lambda: not core.facts.of("a.py", "diagnostic"))


@pytest.mark.timeout(60)
def test_definition_goes_through_the_code_model(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(DEFS)
    core.documents.open("a.py")
    call = Location("a.py", Range(Position(3, 0), Position(3, 0)))

    found = _wait(lambda: core.code_model.definition(call))

    assert found, "no definition"
    assert found[0].path == "a.py"
    assert found[0].range.start.line == 0
    assert found[0].range.start.character == 4


@pytest.mark.timeout(60)
def test_extra_paths_follow_the_active_build_folder(core, tmp_path):
    core, _plugin = core
    build = tmp_path / "builddir"
    python_path = build / "python"
    python_path.mkdir(parents=True)
    (python_path / "helper.py").write_text("VALUE = 1\n")
    (tmp_path / "a.py").write_text("import helper\n")

    core.documents.open("a.py")

    def unresolved():
        return [
            fact
            for fact in core.facts.of("a.py", "diagnostic")
            if "could not be resolved" in fact.message
        ]

    assert _wait(unresolved), "the import was resolved without the extra path"
    core.workspace.set_active_build(
        BuildFolder(
            path=build,
            name="builddir",
            compile_commands=None,
            python_paths=[python_path],
        )
    )

    assert _wait(lambda: not unresolved())


@pytest.mark.timeout(60)
def test_diagnostics_list_returns_the_facts(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)
    core.documents.open("a.py")
    assert _wait(lambda: core.facts.of("a.py", "diagnostic"))

    rows = core.commands.run("diagnostics.list", path="a.py")

    assert rows
    assert rows[0]["path"] == "a.py"
    assert rows[0]["severity"] == "error"
    assert core.commands.run("diagnostics.list") == rows


class _FakeSession:
    last = None

    def __init__(self, *args, **kwargs):
        self.calls = []
        _FakeSession.last = self

    def start(self):
        pass

    def stop(self):
        pass

    def open(self, *args):
        self.calls.append(("open",) + args)

    def change(self, *args):
        self.calls.append(("change",) + args)

    def close(self, *args):
        self.calls.append(("close",) + args)


def test_an_edit_is_forwarded_as_a_change(monkeypatch, tmp_path):
    monkeypatch.setattr("candide.lsp.session.LspSession", _FakeSession)
    core = _core(tmp_path)
    teardown = activate(core)
    try:
        (tmp_path / "a.py").write_text("x = 1\n")
        core.documents.open("a.py")
        core.documents.change("a.py", "x = 2\n")

        calls = _FakeSession.last.calls
        assert [call[0] for call in calls] == ["open", "change"]
        assert calls[-1][2] == "x = 2\n"
        assert calls[-1][3] == 1
    finally:
        teardown()


def test_the_plugin_is_an_entry_point():
    names = {
        entry_point.name
        for entry_point in importlib.metadata.entry_points(group="candide.plugins")
    }

    assert "python" in names


def test_activating_clears_stale_language_server_facts(tmp_path):
    core = _core(tmp_path)
    core.facts.replace(
        "lsp:python",
        "a.py",
        [
            Fact(
                kind="diagnostic",
                location=Location("a.py", Range(Position(0, 0), Position(0, 1))),
                source="lsp:python",
                version=0,
                message="stale",
            )
        ],
    )

    teardown = activate(core)
    try:
        assert core.facts.of("a.py", "diagnostic") == []
    finally:
        teardown()


def test_extra_paths_reach_only_the_servers_that_read_them(tmp_path):
    core = _core(tmp_path)
    servers = {server.name: server for server in Languages.load_builtin().get("python").servers}

    basedpyright = _settings(core, None, servers["basedpyright"])
    pyright = _settings(core, None, servers["pyright"])

    assert basedpyright["basedpyright"]["analysis"]["extraPaths"] == []
    assert pyright["python"]["analysis"]["extraPaths"] == []
    assert _settings(core, None, servers["ty"]) == {}


def test_a_script_is_checked_with_its_own_packages_once_it_ran(monkeypatch, tmp_path):
    made = tmp_path / "cache" / "environments-v2" / "a-1f"
    monkeypatch.setattr("candide.plugins.open_scripts.script_python", lambda script, root: made / "bin" / "python" if made.exists() else None)
    monkeypatch.setattr("candide.lsp.session.LspSession", _FakeSession)
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("# /// script\n# dependencies = ['rich']\n# ///\n")
    (root / "plain.py").write_text("")
    Trust().trust(root)
    core = _core(root)
    teardown = activate(core)
    plugin = teardown.__self__
    server = next(each for each in Languages.load_builtin().get("python").servers if each.name == "basedpyright")
    paths = lambda: plugin._settings(core, None, server)["basedpyright"]["analysis"]["extraPaths"]
    try:
        core.documents.open("plain.py")
        core.documents.open("a.py")
        first = _FakeSession.last
        packages = made / "lib" / "python3.14" / "site-packages"
        packages.mkdir(parents=True)
        core.output.finish(core.output.start("a.py", channel="run"), "done")
        assert _wait(lambda: paths() == [str(packages)]) and _wait(lambda: _FakeSession.last is not first)
        (root / ".venv" / "bin").mkdir(parents=True)
        (root / ".venv" / "pyvenv.cfg").write_text("")
        (root / ".venv" / "bin" / "python").write_text("")
        assert paths() == []  # the project's own
    finally:
        teardown()
        core.close()


def test_the_choose_command_saves_the_server_and_lists_as_runnable(core, monkeypatch):
    core, _teardown = core
    monkeypatch.setattr(server_choice, "installed", lambda server: True)

    core.commands.run("language.choose_server", language="python", server="ty")

    assert server_choice.chosen(Languages.load_builtin().get("python")).name == "ty"
    assert "language.choose_server" in {info.name for info in core.commands.list()}


def test_empty_diagnostics_clear_the_files_facts(core, tmp_path):
    core, teardown = core
    plugin = teardown.__self__
    (tmp_path / "a.py").write_text(BAD)
    core.documents.open("a.py")
    assert _wait(lambda: core.facts.of("a.py", "diagnostic"))

    plugin._publish_diagnostics("a.py", 1, [])

    assert core.facts.of("a.py", "diagnostic") == []


def test_a_trusted_projects_own_python_is_the_checkers(tmp_path):
    from candide.core.core import open_workspace
    from candide.core.workspace import project_python

    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("")
    core = open_workspace(tmp_path)
    server = next(s for s in core.languages.for_path("a.py").servers if s.name == "basedpyright")
    assert "pythonPath" not in _settings(core, None, server).get("python", {})
    Trust().trust(tmp_path)
    settings = _settings(core, None, server)
    assert settings["python"]["pythonPath"] == str(project_python(core.workspace.root))
    assert settings["basedpyright"]["analysis"]["typeCheckingMode"] == "standard"
    core.close()


def test_a_project_that_sets_up_pyright_is_not_judged_by_the_rules_of_another_checker(tmp_path):
    from candide.lsp.session import Diagnostic
    from candide.plugins.python_lang import PythonLanguage

    (tmp_path / "src").mkdir()
    (tmp_path / "pyproject.toml").write_text("[tool.pyright]\ninclude = ['src']\n")
    core = _core(tmp_path)
    plugin = PythonLanguage(core)
    plugin.restart = lambda: None
    at = Range(Position(0, 0), Position(0, 1))
    rules = [("warning", "reportAny"), ("warning", "reportUnusedVariable"), ("error", "reportReturnType"), ("error", "reportUndefinedVariable"), ("error", "")]

    def told(path):
        plugin._publish_diagnostics(path, 1, [Diagnostic(at, severity, "x", rule) for severity, rule in rules])
        return [(fact.data["code"], fact.data["severity"]) for fact in core.facts.of(path, "diagnostic")]

    try:
        assert sorted(told("src/a.py")) == [("", "error"), ("reportReturnType", "error"), ("reportUndefinedVariable", "error"), ("reportUnusedVariable", "hint")]
        assert sorted(told("tests/a.py")) == [("", "error"), ("reportUndefinedVariable", "error")]
        (tmp_path / "pyproject.toml").write_text("[tool.pyright]\ntypeCheckingMode = 'strict'\n")
        plugin._files_changed({"pyproject.toml"})
        assert len(told("tests/a.py")) == len(rules)
    finally:
        core.close()


def _checker(core, plugin) -> dict:
    server = next(s for s in core.languages.for_path("a.py").servers if s.name == "basedpyright")
    return plugin._settings(core, None, server)["basedpyright"]["analysis"]


def test_the_stubs_of_the_board_take_the_place_of_the_standard_library(tmp_path):
    core = _core(tmp_path)
    servers = {server.name: server for server in Languages.load_builtin().get("python").servers}
    stubs = tmp_path / "stubs"

    assert "typeshedPaths" not in _settings(core, None, servers["basedpyright"])["basedpyright"]["analysis"]
    core.board_names.say(lambda _path: True, stubs)
    settings = _settings(core, None, servers["basedpyright"])

    for section in ("basedpyright", "python"):
        assert settings[section]["analysis"]["extraPaths"][0] == str(stubs)
        assert settings[section]["analysis"]["typeshedPaths"] == [str(stubs)]
    core.board_names.forget()
    assert "typeshedPaths" not in _settings(core, None, servers["pyright"])["python"]["analysis"]
    core.close()


def test_the_server_looks_where_the_board_does(tmp_path):
    core = _core(tmp_path)
    server = Languages.load_builtin().get("python").servers[0]
    core.board_names.say(lambda _path: True, None, [tmp_path / "lib"])

    assert _settings(core, None, server)["basedpyright"]["analysis"]["extraPaths"] == [str(tmp_path / "lib")]
    core.close()


def test_a_file_for_the_board_keeps_only_what_is_a_real_mistake(tmp_path):
    from candide.lsp.session import Diagnostic
    from candide.plugins.python_lang import PythonLanguage

    (tmp_path / "main.py").write_text("import machine\n")
    core = _core(tmp_path)
    core.settings.set("python_types", True)  # what the checker says of a type is told too, but for the board's own names
    core.board_names.say(lambda path: path == "main.py", None)
    plugin = PythonLanguage(core)
    plugin.restart = lambda: None
    at = Range(Position(0, 0), Position(0, 1))
    items = [
        Diagnostic(at, "error", 'Import "machine" could not be resolved', "reportMissingImports"),
        Diagnostic(at, "error", '"nope" is not defined', "reportUndefinedVariable"),
    ]

    def told(path):
        plugin._publish_diagnostics(path, 1, items)
        return [fact.message for fact in core.facts.of(path, "diagnostic")]

    try:
        assert told("main.py") == ['"nope" is not defined']
        assert len(told("tool.py")) == 2
    finally:
        plugin.stop()
        core.close()


def test_type_errors_are_told_where_the_project_checks_types_or_the_user_wants_them(tmp_path):
    from candide.lsp.session import Diagnostic
    from candide.plugins.python_lang import PythonLanguage

    core = _core(tmp_path)
    plugin = PythonLanguage(core)
    restarts = queue.Queue()
    plugin.restart = lambda: restarts.put(1)
    at = Range(Position(0, 0), Position(0, 1))
    items = [
        Diagnostic(at, "error", 'Cannot access attribute "size" for class "Config"', "reportAttributeAccessIssue"),
        Diagnostic(at, "error", '"arrray" is not a known attribute of module "numpy"', "reportAttributeAccessIssue"),
        Diagnostic(at, "error", '"_" is not defined', "reportUndefinedVariable"),  # gettext's
    ]

    def told() -> int:
        plugin._publish_diagnostics("a.py", 1, items)
        return len(core.facts.of("a.py", "diagnostic"))

    try:
        assert _checker(core, plugin)["typeCheckingMode"] == "off" and told() == 1

        core.settings.set("python_types", True)
        restarts.get(timeout=5)
        assert _checker(core, plugin)["typeCheckingMode"] == "standard" and told() == 2
        core.settings.set("python_types", False)
        restarts.get(timeout=5)

        (tmp_path / "pyproject.toml").write_text("[tool.mypy]\nstrict = true\n")
        plugin._files_changed({"pyproject.toml"})
        restarts.get(timeout=5)
        assert _checker(core, plugin)["typeCheckingMode"] == "standard" and told() == 2
        plugin._files_changed({"pyproject.toml"})  # changed in something else: the server goes on
        assert restarts.empty()
    finally:
        plugin.stop()

