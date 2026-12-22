"""What one meets in the first minutes: the tree, the status bar, the Problems panel, recent files."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "a.txt").write_text("one\n")
    (tmp_path / "src" / "b.txt").write_text("é = 1\nlast\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def window(folder):
    window = build_window(open_workspace(folder))
    yield window
    window.close()


def test_the_tree_shows_the_open_file(window):
    assert "a.txt" in prism._texts(window)  # the project's folder starts open
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/b.txt"))
        app.wait_until(lambda: window.files.selected == window.tree_source.id_of("src/b.txt"), 5)


def test_the_status_bar_tells_the_place_in_characters(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/b.txt"))
        _on_logic_thread(window, app, lambda: window._documents["src/b.txt"].set_caret(0, 3))
        app.wait_until(lambda: window.caret_place.value == "Ln 1, Col 3", 5)


def test_a_problem_of_another_file_shows_and_opens(window):
    at = Position(1, 2)
    fact = Fact("diagnostic", Location("src/b.txt", Range(at, at)), "test", None, "bad", data={"severity": "error"})
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        window.core.facts.replace("test", "src/b.txt", [fact])
        app.wait_until(lambda: window.problem_count.value == "1 error", 5)
        source = window.problems_source
        _on_logic_thread(window, app, lambda: source.activate(source.child_at(source.root_at(0), 0)))
        app.wait_until(lambda: window.caret_place.value == "Ln 2, Col 3" and window.current_path == "src/b.txt", 5)


def test_recent_files_come_back_and_name_only_the_projects(folder, tmp_path_factory):
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: (window._open("a.txt"), window._open("src/b.txt")))
    window.close()
    kept = folder / ".candide" / "recent_files.json"
    assert json.loads(kept.read_text()) == ["src/b.txt", "a.txt"]
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("x")
    kept.write_text(json.dumps([str(outside), "../secret", "gone.txt", "a.txt"]))
    window = build_window(open_workspace(folder))
    assert window._recent == ["a.txt"] and window.start_files.to_list() == ["a.txt"]
    window.close()


def test_caches_are_not_project_files(tmp_path):
    for name in (".ruff_cache/CACHEDIR.TAG", ".ruff_cache/0.1/x", "node_modules/m/i.js", "a.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    core = open_workspace(tmp_path)
    assert [str(path) for path in core.workspace.files()] == ["a.txt"]
    core.close()
