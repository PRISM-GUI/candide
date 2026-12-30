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
# How long a worker's answer may take: the window's start keeps them busy, seconds more on a loaded computer
ANSWER_SECONDS = 15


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
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "bench/speed.cpp")
        _errors(window, "bench/speed.cpp", "warning")
        app.wait_until(lambda: window.problems_source.root_count() == 1, ANSWER_SECONDS)
        assert not _said(window) and not window._unbuilt._known
        _errors(window, "bench/speed.cpp")
        app.wait_until(lambda: _said(window).startswith("The build does not compile bench/speed.cpp"), ANSWER_SECONDS)
        assert window._offers._waiting["build.unbuilt"].button == "Open bench/meson.build"
        _open(window, app, "meson.build")
        app.wait_until(lambda: not _said(window), ANSWER_SECONDS)
        _open(window, app, "bench/speed.cpp")
        app.wait_until(lambda: _said(window), ANSWER_SECONDS)
        _compiled(tmp_path, "src/in.cpp", "bench/speed.cpp")
        _on_logic_thread(window, app, window._build_folder_changed)
        app.wait_until(lambda: not _said(window), ANSWER_SECONDS)


def test_a_file_that_a_compiled_one_includes_is_right_as_it_is(window):
    with prism.headless(window, timeout=40) as app:
        app.wait_until(lambda: window.core.module_map is not None and list(window.core.module_map.uses()), ANSWER_SECONDS)
        _open(window, app, "src/part.cpp")
        _errors(window, "src/part.cpp")
        app.wait_until(lambda: window._unbuilt._known == {"src/part.cpp": False}, ANSWER_SECONDS)
        assert not _said(window)


def test_once_the_user_knows_it_is_not_said_again(window):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "bench/speed.cpp")
        _errors(window, "bench/speed.cpp")
        app.wait_until(lambda: _said(window), ANSWER_SECONDS)
        _on_logic_thread(window, app, window._offers._waiting["build.unbuilt"].refuse)
        _on_logic_thread(window, app, window._unbuilt.look)
        assert not _said(window)
        _open(window, app, "bench/other.cpp")
        _errors(window, "bench/other.cpp")
        app.wait_until(lambda: "bench/other.cpp" in _said(window), ANSWER_SECONDS)


def test_the_build_file_to_open_is_the_nearest():
    files = ["CMakeLists.txt", "a/b/CMakeLists.txt", "a/b/c/x.cpp"]
    assert [nearest_above(path, "CMakeLists.txt", files) for path in ("a/b/c/x.cpp", "a/x.cpp", "x.cpp")] == ["a/b/CMakeLists.txt", "CMakeLists.txt", "CMakeLists.txt"]


def test_a_file_of_another_folder_that_is_built_by_itself(tmp_path):
    for name in ("pc", "board"):
        (tmp_path / name / "b/meson-info").mkdir(parents=True)
        (tmp_path / name / "meson.build").write_text(f"project('{name}', 'cpp')\n")
        (tmp_path / name / "main.cpp").write_text("int a;\n")
        (tmp_path / name / "b/meson-info/meson-info.json").write_text(json.dumps({"directories": {"source": str(tmp_path / name)}}))
        (tmp_path / name / "b/meson-info/intro-targets.json").write_text("[]")
        said = [{"directory": str(tmp_path / name / "b"), "file": str(tmp_path / name / "main.cpp"), "command": "c++ -c ../main.cpp"}]
        (tmp_path / name / "b/compile_commands.json").write_text(json.dumps(said))
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran = []
    try:
        with prism.headless(window, timeout=40) as app:
            app.wait_until(lambda: window.core.workspace.active_build is not None and window.core.workspace.active_build.name == "board/b", ANSWER_SECONDS)
            window._run_command = lambda command, /, **given: ran.append((command, given))
            _open(window, app, "pc/main.cpp")
            _errors(window, "pc/main.cpp")
            app.wait_until(lambda: _said(window) == "pc/main.cpp is part of pc, and board/b is what is built: some of the errors shown there may not be real.", ANSWER_SECONDS)
            offer = window._offers._waiting["build.unbuilt"]
            assert offer.button == "Use pc/b"
            offer.act()
            assert ran == [("meson.select", {"name": "pc/b"})]
            (tmp_path / "pc/b/meson-info/meson-info.json").unlink()
            _on_logic_thread(window, app, window._unbuilt.build_changed)
            app.wait_until(lambda: window._offers._waiting["build.unbuilt"].button == "Set up pc\u2026", ANSWER_SECONDS)
            (tmp_path / "board/b/compile_commands.json").unlink()  # one that could not be set up
            _on_logic_thread(window, app, lambda: (window._offers.withdraw("build.unbuilt"), window._unbuilt.build_changed()))
            app.wait_until(lambda: _said(window), ANSWER_SECONDS)
    finally:
        window.close()


def test_a_file_of_a_project_inside_is_opened_with_it(window, tmp_path, monkeypatch):
    for name, text in {"boards/one/CMakeLists.txt": "project(one)\n", "boards/one/main/CMakeLists.txt": "idf_component_register()\n", "boards/one/main/app.cpp": "int d;\n"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True, parents=True)
        (tmp_path / name).write_text(text)
    window._workspace_changed([str(tmp_path / "boards")])
    launched = []
    monkeypatch.setattr(window._new_project, "launch", launched.append)
    with prism.headless(window, timeout=40) as app:
        app.wait_until(lambda: "boards/one/main/app.cpp" in window.core.workspace.files(), ANSWER_SECONDS)
        _open(window, app, "boards/one/main/app.cpp")
        _errors(window, "boards/one/main/app.cpp")
        app.wait_until(lambda: "is part of boards/one, a project of its own" in _said(window), ANSWER_SECONDS)
        _on_logic_thread(window, app, window._offers._waiting["build.unbuilt"].act)
        assert launched == [tmp_path / "boards/one"]
