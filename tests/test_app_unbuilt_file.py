"""One line says that the errors of a file the build does not compile may not be real."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.facts import Fact, Location, Position, Range
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.ui.unbuilt_file import nearest_above
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    for name, text in {
        "meson.build": "project('p', 'cpp')\n", "bench/meson.build": "", "src/in.cpp": '#include "part.cpp"\n', "src/part.cpp": "int a;\n",
        "bench/speed.cpp": "int b;\n", "bench/other.cpp": "int c;\n",
    }.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    (tmp_path / "b").mkdir()
    _compiled(tmp_path, "src/in.cpp")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    window.core.workspace.set_active_build(BuildFolder(tmp_path / "b", "b", tmp_path / "b/compile_commands.json", []))
    yield window
    window.close()


def _compiled(root, *files):
    said = [{"directory": str(root / "b"), "file": str(root / file), "command": f"c++ -c {root / file}"} for file in files]
    (root / "b/compile_commands.json").write_text(json.dumps(said))


def _errors(window, path, severity="error"):
    place = Location(path, Range(Position(0, 0), Position(0, 1)))
    window.core.facts.replace("clangd", path, [Fact("diagnostic", place, "clangd", None, "unknown type", data={"severity": severity})])


def _said(window) -> str:
    offer = window._offers._waiting.get("build.unbuilt")
    return offer.text if offer else ""


def _open(window, app, path):
    _on_logic_thread(window, app, lambda: window._open(path))


def test_it_is_said_of_the_shown_file_once_it_has_errors(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        _open(window, app, "bench/speed.cpp")
        _errors(window, "bench/speed.cpp", "warning")
        app.wait_until(lambda: window.problems_source.root_count() == 1, 5)
        assert not _said(window) and not window._unbuilt._known
        _errors(window, "bench/speed.cpp")
        app.wait_until(lambda: _said(window).startswith("The build does not compile bench/speed.cpp"), 5)
        assert window._offers._waiting["build.unbuilt"].button == "Open bench/meson.build"
        _open(window, app, "meson.build")
        app.wait_until(lambda: not _said(window), 5)
        _open(window, app, "bench/speed.cpp")
        app.wait_until(lambda: _said(window), 5)
        _compiled(tmp_path, "src/in.cpp", "bench/speed.cpp")
        _on_logic_thread(window, app, window._build_folder_changed)
        app.wait_until(lambda: not _said(window), 5)


def test_a_file_that_a_compiled_one_includes_is_right_as_it_is(window):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.core.module_map is not None and list(window.core.module_map.uses()), 10)
        _open(window, app, "src/part.cpp")
        _errors(window, "src/part.cpp")
        app.wait_until(lambda: window._unbuilt._known == {"src/part.cpp": False}, 5)
        assert not _said(window)


def test_once_the_user_knows_it_is_not_said_again(window):
    with prism.headless(window, timeout=20) as app:
        _open(window, app, "bench/speed.cpp")
        _errors(window, "bench/speed.cpp")
        app.wait_until(lambda: _said(window), 5)
        _on_logic_thread(window, app, window._offers._waiting["build.unbuilt"].refuse)
        _on_logic_thread(window, app, window._unbuilt.look)
        assert not _said(window)
        _open(window, app, "bench/other.cpp")
        _errors(window, "bench/other.cpp")
        app.wait_until(lambda: "bench/other.cpp" in _said(window), 5)


def test_the_build_file_to_open_is_the_nearest():
    files = ["CMakeLists.txt", "a/b/CMakeLists.txt", "a/b/c/x.cpp"]
    assert [nearest_above(path, "CMakeLists.txt", files) for path in ("a/b/c/x.cpp", "a/x.cpp", "x.cpp")] == ["a/b/CMakeLists.txt", "CMakeLists.txt", "CMakeLists.txt"]
