import concurrent.futures
import json
import shutil
import subprocess
import sys
import time

import pytest

from conftest import write_program

from candide.core import server_choice, tools
from candide.core.code_model import CodeModel, TextEdit
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Formatter, Language, Languages, Server
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins.lsp_language import (
    LspLanguage,
    Spec,
    choose_formatter,
    choose_server,
    format_edits,
    install_server,
    update_servers,
)


def _core(tmp_path, languages=None):
    workspace = Workspace(tmp_path)
    languages = languages or Languages.load_builtin()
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
def started():
    """Makes an LspLanguage and stops it after the test: its format worker must not outlive it."""
    languages = []

    def start(core, spec):
        languages.append(LspLanguage(core, spec))
        return languages[-1]

    yield start
    for language in languages:
        language.stop()


def test_a_question_asked_as_the_server_restarts_reaches_the_server_it_found(monkeypatch):
    class Session:
        def definition_async(self, loc):
            future = concurrent.futures.Future()
            future.set_result([loc])
            return future

    sessions = iter([Session(), None])
    monkeypatch.setattr(LspLanguage, "_session", property(lambda _self: next(sessions, None)))
    language = object.__new__(LspLanguage)
    loc = Location("a.py", Range(Position(0, 0), Position(0, 0)))

    assert language.definition_async(loc).result() == [loc]


def _write_script(tmp_path, body):
    script = tmp_path / "formatter.py"
    script.write_text(body, encoding="utf-8")
    return str(script)


def test_format_edits_is_empty_when_unchanged():
    assert format_edits("a.py", "x = 1\n", "x = 1\n") == []


def test_format_edits_replaces_the_whole_text():
    text = "a = 1\nprint('é') 🚀"
    output = "a = 1\nprint('é') 🚀\n"

    [edit] = format_edits("a.py", text, output)

    # the emoji takes two UTF-16 units in the last line
    assert edit == TextEdit("a.py", Range(Position(0, 0), Position(1, 13)), output)


def test_format_edits_end_of_a_trailing_newline():
    [edit] = format_edits("a.py", "x\n", "x\ny\n")

    assert edit.range == Range(Position(0, 0), Position(1, 0))


def _formatted_by(*command):
    """Languages whose Python files that command formats."""
    return Languages([Language("python", ["*.py"], "", formatters=[Formatter("fake", [str(each) for each in command])])])


def test_formatter_runs_on_the_open_text(tmp_path, started):
    script = _write_script(
        tmp_path,
        "import pathlib, sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        "pathlib.Path(sys.argv[0]).with_name('argv.txt').write_text(sys.argv[1], encoding='utf-8')\n"
        "sys.stdout.buffer.write(data.upper().encode('utf-8'))\n",
    )
    core = _core(tmp_path, _formatted_by(sys.executable, script, "{path}"))
    language = started(core, Spec(language="python"))
    (tmp_path / "a.py").write_text("on disk\n", encoding="utf-8")
    core.documents.open("a.py")
    core.documents.change("a.py", "x = 1\n")

    edits = language.formatting_async("a.py", 4, True).result(5)

    assert edits == [TextEdit("a.py", Range(Position(0, 0), Position(1, 0)), "X = 1\n")]
    assert (tmp_path / "argv.txt").read_text(encoding="utf-8") == "a.py"


def test_a_plugin_adds_settings_that_are_no_group(tmp_path, started):
    core = _core(tmp_path)
    core.server_settings["rust"] = lambda: {"linkedProjects": ["a/Cargo.toml"], "cargo": {"features": ["x"]}}
    spec = Spec("rust", settings=lambda _core, _build, _server: {"cargo": {"target": "y"}})
    server = core.languages.get("rust").servers[0]
    said = started(core, spec)._settings_of(server)
    assert said["linkedProjects"] == ["a/Cargo.toml"] and said["cargo"]["features"] == ["x"]


def test_a_formatter_told_which_lines(tmp_path, started):
    script = _write_script(tmp_path, "import sys\nprint(sys.argv[1:])\n")
    languages = _formatted_by(sys.executable, script, "{path}")
    core = _core(tmp_path, languages)
    language = started(core, Spec(language="python"))
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="fake formats whole files only"):
        language.formatting_async("a.py", 4, True, (2, 3)).result(5)
    languages.get("python").formatters[0].lines.append("--range={first}:1-{after}:1,{last}")
    (edit,) = language.formatting_async("a.py", 4, True, (2, 3)).result(5)
    assert edit.new_text == "['a.py', '--range=2:1-4:1,3']\n"


@pytest.mark.skipif(shutil.which("clang-format") is None, reason="no clang-format here")
def test_clang_format_leaves_the_other_lines(tmp_path, started):
    core = _core(tmp_path)
    core.settings.set_entry("formatters", "cpp", "clang-format")
    language = started(core, Spec(language="cpp"))
    (tmp_path / "a.cpp").write_text("int  a;\nint  b;\nint  c;\n", encoding="utf-8")
    (edit,) = language.formatting_async("a.cpp", 4, True, (2, 2)).result(20)
    assert edit.new_text == "int  a;\nint b;\nint  c;\n"


def test_failing_formatter_raises_with_its_stderr(tmp_path, started):
    script = _write_script(
        tmp_path,
        "import sys\nprint('boom: not a python file', file=sys.stderr)\nsys.exit(1)\n",
    )
    core = _core(tmp_path, _formatted_by(sys.executable, script, "{path}"))
    language = started(core, Spec(language="python"))
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="boom: not a python file"):
        language.formatting_async("a.py", 4, True).result(5)


def test_formatting_without_a_session_answers_empty(tmp_path, started):
    core = _core(tmp_path)
    language = started(core, Spec(language="python"))

    assert language.formatting_async("a.py", 4, True).result(5) == []


def test_formatter_not_on_the_path_uses_the_session(tmp_path, started):
    core = _core(tmp_path, _formatted_by("no-such-formatter", "-"))
    language = started(core, Spec(language="python"))
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    assert language.formatting_async("a.py", 4, True).result(5) == []


def test_a_chosen_formatter_that_is_missing_is_said(tmp_path, started):
    core = _core(tmp_path, _formatted_by("no-such-formatter", "-"))
    core.settings.set_entry("formatters", "python", "fake")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="fake is not installed"):
        started(core, Spec(language="python")).formatting_async("a.py", 4, True).result(5)


def test_choosing_a_missing_formatter_installs_it(tmp_path):
    core = _core(tmp_path)

    choose_formatter(core, "python", "black", run=_pip("black"))

    assert tools.executable("black").exists()
    assert core.settings.current.formatters == {"python": "black"}
    with pytest.raises(ValueError, match="no formatter"):
        choose_formatter(core, "python", "rm")


def test_code_actions_without_a_session_answers_empty(tmp_path, started):
    core = _core(tmp_path)
    language = started(core, Spec(language="python"))

    at = Location("a.py", Range(Position(0, 0), Position(0, 1)))

    assert language.code_actions_async(at).result(5) == []


FAKE_SERVER = """
import json
import sys

name, log = sys.argv[1], sys.argv[2]
stream = sys.stdin.buffer


def record(line):
    with open(log, "a", encoding="utf-8") as out:
        out.write(line + "\\n")


def read_message():
    length = None
    while (line := stream.readline().strip()):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    return None if length is None else json.loads(stream.read(length))


record(name + " started")
while (message := read_message()) is not None:
    if message.get("method") == "exit":
        break
    if message.get("method") in ("initialize", "shutdown"):
        result = {"capabilities": {}} if message["method"] == "initialize" else None
        body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
        sys.stdout.buffer.write(b"Content-Length: " + str(len(body)).encode() + b"\\r\\n\\r\\n" + body)
        sys.stdout.buffer.flush()
    elif message.get("method") == "textDocument/didOpen":
        record(name + " opened " + message["params"]["textDocument"]["uri"])
    elif message.get("method") == "workspace/didChangeWatchedFiles":
        for change in message["params"]["changes"]:
            record(name + " file " + str(change["type"]) + " " + change["uri"].rpartition("/")[2])
"""


def _fake_server(tmp_path, name):
    script = tmp_path / f"{name}.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    return Server(name, [sys.executable, str(script), name, str(tmp_path / "log.txt")])


def _log(tmp_path) -> list[str]:
    log = tmp_path / "log.txt"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _wait_for_line(tmp_path, prefix: str, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(line.startswith(prefix) for line in _log(tmp_path)):
            return True
        time.sleep(0.05)
    return False


@pytest.mark.timeout(90)
def test_the_server_hears_of_the_files_changed_on_disk(tmp_path):
    fake = Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert plugin.wait_ready(30)

        (tmp_path / "b.fake").write_text("new\n", encoding="utf-8")
        plugin._files_changed({"b.fake"})
        plugin._files_changed({"b.fake"})
        (tmp_path / "b.fake").unlink()
        plugin._files_changed({"b.fake"})
        (tmp_path / "b.fake").write_text("back\n", encoding="utf-8")
        plugin._files_changed({"b.fake"})
        plugin._files_changed({"last.fake"})

        assert _wait_for_line(tmp_path, "server file 3 last.fake")
        told = [line for line in _log(tmp_path) if "b.fake" in line]
        created, changed, deleted = (f"server file {kind} b.fake" for kind in (1, 2, 3))
        assert told == [created, changed, deleted, created]
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_choosing_a_server_starts_it_when_the_first_one_was_missing(tmp_path):
    missing = Server("missing", ["no-such-server-xyz"])
    fake = Language(
        "fake", ["*.fake"], "", servers=[missing, _fake_server(tmp_path, "second")]
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")

        choose_server(core, "fake", "second")

        assert _wait_for_line(tmp_path, "second opened")
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_a_server_that_is_not_installed_is_refused_and_the_session_kept(tmp_path):
    ghost = Server("ghost", ["no-such-server-xyz"])
    fake = Language(
        "fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "first"), ghost]
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")
        session = plugin._session

        with pytest.raises(ValueError, match="ghost is not installed"):
            choose_server(core, "fake", "ghost")

        assert plugin._session is session
        assert server_choice.chosen(fake).name == "first"
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_choosing_the_server_in_use_keeps_the_session_and_says_so(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _fake_server(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    statuses = []
    core.set_status = statuses.append
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")
        session = plugin._session

        choose_server(core, "fake", "first")

        assert plugin._session is session
        assert statuses[-1] == "Fake: first is already in use"
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_a_switch_names_the_new_server_in_the_status(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _fake_server(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    statuses = []
    core.set_status = statuses.append
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")

        choose_server(core, "fake", "second")

        assert _wait_for_line(tmp_path, "second opened")
        assert statuses[-1] == "Fake: second"
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_choosing_another_server_restarts_it_and_reopens_the_documents(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _fake_server(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")

        choose_server(core, "fake", "second")

        assert _wait_for_line(tmp_path, "second opened")
    finally:
        plugin.stop()


def _done(argv, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(argv, returncode, stdout, stderr)


def _pip(name, failing=False, versions=None):
    """A pip stand-in: making the venv makes its python, an install drops the fake server `name`
    into the tools folder, and `pip list` answers `versions`, one listing per call."""
    listings = iter(versions or [])

    def run(argv, **kwargs):
        if "venv" in argv:
            tools.executable("python").parent.mkdir(parents=True, exist_ok=True)
            tools.executable("python").touch()
        elif "list" in argv:
            return _done(argv, stdout=json.dumps(next(listings)))
        elif failing:
            return _done(argv, 1, stderr="ERROR: boom\n")
        elif "install" in argv and not tools.executable(name).exists():
            write_program(tools.executable(name).parent, name, FAKE_SERVER)
        return _done(argv)

    return run


def _installable(tmp_path, name):
    return Server(name, [name, name, str(tmp_path / "log.txt")], install=name)


def test_installing_a_missing_server_starts_it(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _installable(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")

        install_server(core, "fake", "second", run=_pip("second"))

        assert _wait_for_line(tmp_path, "second opened")
        assert server_choice.chosen(fake).name == "second"
    finally:
        plugin.stop()


def test_a_failed_install_keeps_the_running_server(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _installable(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "first opened")
        session = plugin._session

        with pytest.raises(tools.InstallError, match="^Could not install second: ERROR: boom$"):
            install_server(core, "fake", "second", run=_pip("second", failing=True))

        assert plugin._session is session
        assert server_choice.chosen(fake).name == "first"
    finally:
        plugin.stop()


def test_update_restarts_the_chosen_server_when_its_version_changed(tmp_path):
    fake = Language(
        "fake",
        ["*.fake"],
        "",
        servers=[_fake_server(tmp_path, "first"), _installable(tmp_path, "second")],
    )
    core = _core(tmp_path, Languages([fake]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        install_server(core, "fake", "second", run=_pip("second"))
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")
        assert _wait_for_line(tmp_path, "second opened")
        session = plugin._session
        versions = [
            [{"name": "second", "version": "1"}],
            [{"name": "second", "version": "2"}],
        ]

        assert update_servers(core, run=_pip("second", versions=versions)) == "second"

        assert plugin._session is not session
    finally:
        plugin.stop()


def test_a_missing_default_says_how_to_install(tmp_path):
    missing = Server("missing", ["no-such-server-xyz"], install="missing")
    fake = Language("fake", ["*.fake"], "", servers=[missing])
    core = _core(tmp_path, Languages([fake]))
    statuses = []
    core.set_status = statuses.append
    plugin = LspLanguage(core, Spec("fake"))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.documents.open("a.fake")

        assert statuses[-1] == "missing not found \u2014 run Install Language Server"
        assert not plugin.wait_ready(30) and plugin.refusal.startswith('missing is not installed: call language.install_server(language="fake", ')
    finally:
        plugin.stop()


def test_a_missing_server_is_told_of_the_files_one_looks_at_only(tmp_path):
    fake = Language("fake", ["*.fake"], "", servers=[Server("missing", ["no-such-server-xyz"], install="missing")])
    core = _core(tmp_path, Languages([fake]))
    statuses = []
    core.set_status = statuses.append
    (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
    plugin = LspLanguage(core, Spec("fake"))
    try:
        plugin.wake()  # a search over the whole project
        assert statuses == [] and core.documents.get("a.fake") is None
        core.documents.open("a.fake")
        assert statuses == ["missing not found \u2014 run Install Language Server"]
    finally:
        plugin.stop()


def test_the_language_forwards_every_code_provider_request():
    from candide.core.code_model import CodeProvider

    wanted = {n for n in vars(CodeProvider) if not n.startswith("_")}

    assert sorted(n for n in wanted if not hasattr(LspLanguage, n)) == []


@pytest.fixture
def idle(tmp_path, monkeypatch):
    """A language whose server is stopped after a moment without questions, in a project without a window."""
    monkeypatch.setattr("candide.plugins.lsp_language.IDLE_SECONDS", 1.0)
    fake = Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])
    core = _core(tmp_path, Languages([fake]))
    (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
    plugin = LspLanguage(core, Spec("fake"))
    yield plugin, core
    plugin.stop()


def _until(done, seconds=20.0):
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _openings(tmp_path):
    return sum(line.startswith("server opened") for line in _log(tmp_path))


@pytest.mark.timeout(90)
def test_a_server_nobody_asks_is_stopped_and_starts_again_when_asked(idle, tmp_path):
    plugin, core = idle
    core.documents.open("a.fake")
    assert _wait_for_line(tmp_path, "server opened")
    server = plugin._running._client._server

    _until(lambda: plugin.resting and server.returncode is not None)
    core.documents.close("a.fake")
    plugin._files_changed({"a.fake"})
    assert plugin.resting and plugin._running is None  # neither is a question

    core.documents.open("a.fake")
    assert plugin.wait_ready(30) and not plugin.resting
    _until(lambda: _openings(tmp_path) == 2)


@pytest.mark.timeout(90)
def test_the_servers_of_the_files_a_window_opens_with_start_after_it(idle, tmp_path):
    plugin, core = idle
    core.settled.clear()
    core.documents.open("a.fake")
    core.documents.change("a.fake", "typed before\n")
    time.sleep(0.2)
    assert plugin._running is None and not _openings(tmp_path)
    core.settled.set()
    assert _wait_for_line(tmp_path, "server opened")
    assert _openings(tmp_path) == 1


@pytest.mark.timeout(90)
def test_a_window_closed_before_it_was_shown_starts_no_server(idle, tmp_path):
    plugin, core = idle
    core.settled.clear()
    core.documents.open("a.fake")
    plugin.stop()
    core.settled.set()
    time.sleep(0.5)
    assert plugin._running is None and not _openings(tmp_path)


@pytest.mark.timeout(90)
def test_a_question_alone_wakes_the_server_with_the_open_files(idle, tmp_path):
    plugin, core = idle
    core.documents.open("a.fake")
    assert plugin.wait_ready(30)
    _until(lambda: plugin.resting)
    assert plugin.wait_ready(30)
    _until(lambda: _openings(tmp_path) == 2)


@pytest.mark.timeout(90)
def test_a_server_that_is_asked_or_has_a_window_goes_on(idle):
    plugin, core = idle
    core.documents.open("a.fake")
    assert plugin.wait_ready(30)
    server = plugin._running
    until = time.monotonic() + 2.5
    while time.monotonic() < until:
        plugin.hover_async(Location("a.fake", Range(Position(0, 0), Position(0, 0))))
        time.sleep(0.1)
    assert plugin._running is server
    core.window = object()
    time.sleep(2.5)
    assert plugin._running is server
    core.window = None
    _until(lambda: plugin.resting)


@pytest.mark.timeout(90)
def test_a_search_of_the_project_starts_the_server_with_one_of_its_files(tmp_path):
    fake = Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])
    core = _core(tmp_path, Languages([fake, Language("other", ["*.other"], "")]))
    for name in ("a.other", "b.fake", "c.fake"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    plugin = LspLanguage(core, Spec("fake"))
    try:
        assert plugin.asleep and not core.code_model.settling
        assert core.code_model.workspace_symbols_async("x").result(5) == []
        assert core.code_model.settling
        assert core.code_model.wake(30) and not core.code_model.settling and not plugin.asleep
        plugin.workspace_symbols_async("x")
        _until(lambda: _openings(tmp_path) == 1)
        assert core.documents.get("b.fake") is not None and core.documents.get("c.fake") is None
    finally:
        plugin.stop()
    assert core.documents.get("b.fake") is None


def test_a_search_starts_nothing_for_a_language_the_project_has_no_file_of(tmp_path):
    core = _core(tmp_path, Languages([Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])]))
    plugin = LspLanguage(core, Spec("fake"))
    try:
        assert plugin.workspace_symbols_async("x").result(5) == []
        _until(lambda: not core.code_model.settling)
        assert plugin.asleep
        assert not core.code_model.wake(0.1) and not core.code_model.settling
    finally:
        plugin.stop()


def test_imports_are_put_in_order_by_the_formatter_that_can(tmp_path, started):
    script = _write_script(tmp_path, "import sys\nprint(*sorted(sys.stdin.read().split('\\n')[:-1]), sep='\\n')\n")
    fake = Formatter("fake", [sys.executable, "-c", "raise SystemExit(1)"], [sys.executable, str(script), "{path}"])
    core = _core(tmp_path, Languages([Language("python", ["*.py"], "", formatters=[fake])]))
    language = started(core, Spec(language="python"))
    (tmp_path / "a.py").write_text("import sys\nimport os\n", encoding="utf-8")

    edits = language.organize_imports_async("a.py").result(5)

    assert [edit.new_text for edit in edits] == ["import os\nimport sys\n"]


def test_without_a_program_nor_a_server_imports_stay(tmp_path, started):
    core = _core(tmp_path)
    (tmp_path / "a.py").write_text("import sys\n", encoding="utf-8")
    core.documents.open("a.py")
    assert started(core, Spec(language="python")).organize_imports_async("a.py").result(5) == []


@pytest.mark.timeout(90)
def test_a_server_starts_again_only_when_the_build_tells_it_something_new(tmp_path):
    core = _core(tmp_path, Languages([Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])]))
    read = ["one"]

    class Reads(LspLanguage):
        def _read_of_build(self):
            return read[0]

    def build(name):
        return BuildFolder(path=tmp_path / name, name=name, compile_commands=None, python_paths=[])

    plugin = Reads(core, Spec("fake", arguments=lambda folder: [folder.name] if folder is not None else []))
    try:
        (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
        core.workspace.set_active_build(build("one"))
        core.documents.open("a.fake")
        assert plugin.wait_ready(30)
        first = plugin._running
        core.workspace.set_active_build(build("one"))  # built again
        assert plugin._running is first

        read[0] = "two"
        core.workspace.set_active_build(build("one"))
        second = plugin._running
        assert second is not first
        core.workspace.set_active_build(build("two"))
        assert plugin._running is not second
    finally:
        plugin.stop()


def test_a_file_opened_as_the_server_crashes_gets_another_that_stays(tmp_path, monkeypatch):
    core = _core(tmp_path, Languages([Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])]))
    for name in ("a.fake", "b.fake"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    replaced = []
    plugin = LspLanguage(core, Spec("fake"))
    monkeypatch.setattr(plugin, "_replace", lambda *given: replaced.append(given))
    try:
        core.documents.open("a.fake")
        _until(lambda: plugin._running is not None and plugin._running._client is not None)
        dead = plugin._running
        dead._client._server.kill()
        _until(lambda: replaced)
        assert plugin._running is None and not dead.wait_connected(0)
        core.documents.open("b.fake")
        new = plugin._running
        assert new is not None and new is not dead
        LspLanguage._replace(plugin, *replaced[0])
        assert plugin._running is new and new._loop is not None and dead._loop is None
    finally:
        plugin.stop()


@pytest.mark.timeout(90)
def test_a_server_that_crashes_is_started_again_but_not_for_ever(tmp_path):
    core = _core(tmp_path, Languages([Language("fake", ["*.fake"], "", servers=[_fake_server(tmp_path, "server")])]))
    (tmp_path / "a.fake").write_text("x\n", encoding="utf-8")
    statuses = []
    core.set_status = statuses.append
    plugin = LspLanguage(core, Spec("fake"))
    try:
        core.documents.open("a.fake")
        for times in range(1, 4):
            _until(lambda: _openings(tmp_path) == times)
            _until(lambda: plugin._running is not None and plugin._running._client is not None)
            plugin._running._client._server.kill()
            _until(lambda: len(statuses) == times)
        assert ["again" in each and "each time" not in each for each in statuses] == [True, True, False]
        assert plugin._running is None and not plugin.resting
        plugin._files_changed({"a.fake"})
        _until(lambda: _openings(tmp_path) == 4)
    finally:
        plugin.stop()
