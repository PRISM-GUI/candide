"""Going to a line, by its number or by a place pasted from a program's output."""

import concurrent.futures
import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n")
    (tmp_path / "src" / "b.txt").write_text("".join(f"line {n}\n" for n in range(1, 60)))
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _at(window, path, place):
    return lambda: window.current_path == path and window.caret_place.value == place


def test_ctrl_g_goes_to_a_line_of_the_file_shown_and_back(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/b.txt"))
        app.press_keys(["Ctrl+G"])
        app.wait_until(lambda: window.quick_open.open and window.quick_query.value == ":", 5)
        assert window.quick_results.to_list() == ["A line of b.txt, 1 to 60, or line:column"]
        app.type_text("42:3")
        app.wait_until(lambda: window.quick_results.to_list() == ["Go to b.txt:42:3"], 5)
        app.press_keys(["Enter"])
        app.wait_until(_at(window, "src/b.txt", "Ln 42, Col 3"), 5)
        _on_logic_thread(window, app, window._going.go_back)
        app.wait_until(_at(window, "src/b.txt", "Ln 1, Col 1"), 5)


def test_a_line_past_the_end_is_the_last(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: (window._open("a.txt"), window._quick.show(":900")))
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(_at(window, "a.txt", "Ln 4, Col 1"), 5)


def test_go_to_file_takes_a_line_after_the_name(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._quick.show("b:7"))
        assert window.quick_results.to_list() == ["src/b.txt:7"]
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(_at(window, "src/b.txt", "Ln 7, Col 1"), 5)


@pytest.mark.parametrize(
    "said",
    [
        "/builds/ci/project/src/b.txt:7:2: error: expected ';'",
        'Traceback (most recent call last):\n  File "{root}/src/b.txt", line 7, in f',
        "../src/b.txt(7): warning C4100: unused",
    ],
)
def test_a_place_pasted_from_a_program_opens(window, said):
    query = said.replace("{root}", window.core.workspace.root.as_posix())
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._quick.show(query))
        assert window.quick_results.to_list()[0].startswith("src/b.txt:7")
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(lambda: window.caret_place.value.startswith("Ln 7,"), 5)


def test_a_place_in_a_library_opens_read_only(window, tmp_path_factory):
    library = tmp_path_factory.mktemp("elsewhere") / "lib.py"
    library.write_text("a = 1\nb = 2\n")
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._quick.show(f'File "{library.as_posix()}", line 2, in g'))
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(_at(window, library.as_posix(), "Ln 2, Col 1"), 5)
        assert window.current_path in window._library


def test_without_a_file_a_line_goes_nowhere(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._quick.show(":3"))
        assert window.quick_results.to_list() == ["No file is open"]
        _on_logic_thread(window, app, window._quick.accept)
        assert window.current_path is None


@pytest.mark.parametrize("path", ["//server/share/x.py", "\\\\server\\share\\x.py"])
def test_a_link_to_another_computer_is_said_and_not_opened(window, monkeypatch, path):
    opened = []
    monkeypatch.setattr(window, "_open", lambda path, **_kept: opened.append(path))
    with prism.headless(window, timeout=20) as app:
        at = Range(Position(1, 0), Position(1, 0))
        problem = Fact("diagnostic", Location(path, at), "build", None, "wrong", data={"severity": "error", "notes": []})
        for tries in (
            lambda: window._open_link(f"{path}:2:0"), lambda: window.problems_source.open_place(path, 1), lambda: window.problems_source.open(problem),
        ):
            window.status.value = ""
            _on_logic_thread(window, app, tries)
            assert opened == [] and window.status.value == f"{path} is on another computer: not opened"


def test_symbols_of_the_project_come_once_the_server_that_starts_is_ready(tmp_path, monkeypatch):
    from candide.core.code_model import Symbol
    from candide.core.location import Location, Position, Range
    from candide.ui import quick_open_window

    class Server:
        settling, symbols = True, []

        def workspace_symbols_async(self, _query):
            answer = concurrent.futures.Future()
            answer.set_result(self.symbols)
            return answer

    monkeypatch.setattr(quick_open_window, "_AGAIN", 0.05)
    core = open_workspace(tmp_path)
    server = Server()
    core.code_model._providers = {"fake": server}
    window = build_window(core)
    try:
        with prism.headless(window, timeout=30) as app:
            _on_logic_thread(window, app, lambda: window._quick.show("#wid"))
            app.wait_until(lambda: "still reading the project" in window.quick_hint.value, 5)
            server.symbols = [Symbol("Widget", "class", Location("a.py", Range(Position(1, 0), Position(1, 6))))]
            app.wait_until(lambda: len(window.quick_results.to_list()) == 1 and "may be more" in window.quick_hint.value, 5)
            server.settling = False
            _on_logic_thread(window, app, lambda: window._quick.show("#widg"))
            app.wait_until(lambda: "Enter takes the first" in window.quick_hint.value, 5)
    finally:
        window.close()


def test_what_git_ignores_comes_last_and_only_once_something_is_typed(tmp_path):
    (tmp_path / "made").mkdir()
    for name in (".gitignore", "main.py", "made/main.py", "made/other.txt"):
        (tmp_path / name).write_text("made/\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window._git.git is not None, 10)
            _on_logic_thread(window, app, window._quick.show)
            app.wait_until(lambda: window.quick_results.to_list() == ["main.py", ".gitignore"], 10)
            _on_logic_thread(window, app, lambda: setattr(window.quick_query, "value", "main"))
            app.wait_until(lambda: window.quick_results.to_list() == ["main.py", "made/main.py"], 5)
            _on_logic_thread(window, app, lambda: (window._open("made/other.txt"), window._quick.show()))
            app.wait_until(lambda: window.quick_results.to_list() == ["made/other.txt", "main.py", ".gitignore"], 5)
    finally:
        window.close()
