"""What one meets in the first minutes: the tree, the status bar, the Problems panel, recent files."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import names_a_project_file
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
    window.layout.auto_open = "files"
    assert "src" in prism._texts(window)  # the project's folder starts open
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/b.txt"))
        app.wait_until(lambda: window.files.selected == window.tree_source.id_of("src/b.txt"), 5)


def test_the_status_bar_tells_the_place_in_characters(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/b.txt"))
        _on_logic_thread(window, app, lambda: window._documents["src/b.txt"].set_caret(0, 3))
        app.wait_until(lambda: window.caret_place.value == "Ln 1, Col 3", 5)


def test_the_clear_of_a_news_that_passed_leaves_the_newer_one_shown(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._apply_status("the first news"))
        passed = window._news_leaves
        passed.cancel()
        _on_logic_thread(window, app, lambda: window.status_events.send("the second news"))
        app.wait_until(lambda: window.server.value == "the second news", 5)
        passed.function()  # what a timer does when it fires: it posts the clear of its news
        cleared = []
        window._post(lambda: cleared.append(True))
        app.wait_until(lambda: cleared, 5)
        assert window.server.value == "the second news"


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
    kept = folder / ".candide" / "recent_files.kept"
    assert json.loads(kept.read_text()) == ["src/b.txt", "a.txt"]
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("x")
    kept.write_text(json.dumps([str(outside), "../secret", "gone.txt", "a.txt"]))
    window = build_window(open_workspace(folder))
    assert window._recent == ["a.txt"] and [line.text for line in window._start.files.lines] == ["a.txt"]
    window.close()


def test_a_stored_path_leaving_the_project_is_dropped_without_a_look(folder):
    for path in ("/etc/passwd", "\\\\host\\share\\x", "//host/share/x", "C:\\x", "C:x", "a/../../x", "..\\x", ""):
        assert not names_a_project_file(path), path
    assert names_a_project_file("src/b.txt")
    at = Position(0, 0)
    core = open_workspace(folder)
    for path in ("//host/share/x", "a.txt"):
        core.facts.replace("test", path, [Fact("diagnostic", Location(path, Range(at, at)), "test", None, "bad")])
    window = build_window(core)
    assert [fact.location.path for fact in window.problems_source.all()] == ["a.txt"]
    window.close()


def test_caches_are_not_project_files(tmp_path):
    for name in (".ruff_cache/CACHEDIR.TAG", ".ruff_cache/0.1/x", "node_modules/m/i.js", "a.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    core = open_workspace(tmp_path)
    assert [str(path) for path in core.workspace.files()] == ["a.txt"]
    core.close()


def test_the_tree_finds_the_open_file_in_a_large_project(tmp_path):
    for folder in range(50):
        (tmp_path / f"d{folder:02}").mkdir()
        for name in range(100):
            (tmp_path / f"d{folder:02}" / f"f{name:02}.txt").touch()
    window = build_window(open_workspace(tmp_path))
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, lambda: window._open("d49/f50.txt"))
        app.wait_until(lambda: window.files.selected == window.tree_source.id_of("d49/f50.txt"), 10)
    window.close()


def test_what_is_folded_is_written_soon_for_a_candide_that_is_killed(folder):
    (folder / "a.py").write_text("def f():\n    x\n\ndef g():\n    z\n")
    file = folder / ".candide" / "closed_sections.kept"
    kept = lambda: json.loads(file.read_text()) if file.exists() else {}
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        window._documents["a.py"].close_section(3)
        app.wait_until(lambda: kept() == {"a.py": [[3, "def g():"]]}, 10)
        window._documents["a.py"].open_sections()
        app.wait_until(lambda: kept() == {}, 10)
    window.close()


def test_what_is_folded_is_folded_again_when_the_project_is_opened_again(folder):
    code = "def f():\n    if x:\n        y\n\ndef g():\n    z\n"
    (folder / "a.py").write_text(code)
    closed_heads = lambda window: [head for head, _count, closed in window._documents["a.py"].sections if closed]
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        for head in (1, 0):
            window._documents["a.py"].close_section(head)
        app.wait_until(lambda: closed_heads(window) == [0, 1], 5)
    window.close()
    (folder / "a.py").write_text("import x\n\n" + code)
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        app.wait_until(lambda: closed_heads(window) == [2, 3], 5)
        _on_logic_thread(window, app, lambda: window._documents["a.py"].open_sections())
    window.close()
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        assert closed_heads(window) == []
    window.close()
