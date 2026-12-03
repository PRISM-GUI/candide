import sys

import pytest

from candide.core.code_model import CodeModel, TextEdit
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins.lsp_language import LspLanguage, Spec, format_edits


def _core(tmp_path):
    workspace = Workspace(tmp_path)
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
def started():
    """Makes an LspLanguage and stops it after the test: its format worker must not outlive it."""
    languages = []

    def start(core, spec):
        languages.append(LspLanguage(core, spec))
        return languages[-1]

    yield start
    for language in languages:
        language.stop()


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


def test_formatter_runs_on_the_open_text(tmp_path, started):
    core = _core(tmp_path)
    script = _write_script(
        tmp_path,
        "import pathlib, sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        "pathlib.Path(sys.argv[0]).with_name('argv.txt').write_text(sys.argv[1], encoding='utf-8')\n"
        "sys.stdout.buffer.write(data.upper().encode('utf-8'))\n",
    )
    language = started(
        core,
        Spec(
            language="python",
            server=["no-such-server"],
            formatter=[sys.executable, script, "{path}"],
        ),
    )
    (tmp_path / "a.py").write_text("on disk\n", encoding="utf-8")
    core.documents.open("a.py")
    core.documents.change("a.py", "x = 1\n")

    edits = language.formatting_async("a.py", 4, True).result(5)

    assert edits == [TextEdit("a.py", Range(Position(0, 0), Position(1, 0)), "X = 1\n")]
    assert (tmp_path / "argv.txt").read_text(encoding="utf-8") == "a.py"


def test_failing_formatter_raises_with_its_stderr(tmp_path, started):
    core = _core(tmp_path)
    script = _write_script(
        tmp_path,
        "import sys\nprint('boom: not a python file', file=sys.stderr)\nsys.exit(1)\n",
    )
    language = started(
        core,
        Spec(
            language="python",
            server=["no-such-server"],
            formatter=[sys.executable, script, "{path}"],
        ),
    )
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="boom: not a python file"):
        language.formatting_async("a.py", 4, True).result(5)


def test_formatting_without_a_session_answers_empty(tmp_path, started):
    core = _core(tmp_path)
    language = started(core, Spec(language="python", server=["no-such-server"]))

    assert language.formatting_async("a.py", 4, True).result(5) == []


def test_formatter_not_on_the_path_uses_the_session(tmp_path, started):
    core = _core(tmp_path)
    language = started(
        core,
        Spec(
            language="python",
            server=["no-such-server"],
            formatter=["no-such-formatter", "-"],
        ),
    )
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

    assert language.formatting_async("a.py", 4, True).result(5) == []


def test_code_actions_without_a_session_answers_empty(tmp_path, started):
    core = _core(tmp_path)
    language = started(core, Spec(language="python", server=["no-such-server"]))

    at = Location("a.py", Range(Position(0, 0), Position(0, 1)))

    assert language.code_actions_async(at).result(5) == []
