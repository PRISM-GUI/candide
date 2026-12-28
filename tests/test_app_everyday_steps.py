"""Steps of every day: another folder, two files side by side, from one problem to the next, back where one was."""

import pathlib

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.panels import across
from candide.core.recent import RecentFolders
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "here"
    folder.mkdir()
    for name in ("a.txt", "b.txt"):
        (folder / name).write_text("one\ntwo\nthree\n")
    return folder


@pytest.fixture
def window(folder):
    window = build_window(open_workspace(folder))
    yield window
    window.close()


def test_a_folder_opens_from_the_file_menu(window, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(window._new_project, "launch", opened.append)
    monkeypatch.setattr(prism, "choose_files", lambda done, **_how: done([str(tmp_path)], ""))
    with prism.headless(window, timeout=20) as app:
        app.press_keys(["Ctrl+O"])
        app.wait_until(lambda: opened == [tmp_path], 5)


def test_a_recent_folder_opens_from_the_file_menu(window, folder, tmp_path, monkeypatch):
    opened, other = [], tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(window._new_project, "launch", opened.append)
    monkeypatch.setattr(RecentFolders, "folders", lambda _self: [folder, other])
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._menu_chosen("Open Recent…"))
        assert [pathlib.Path(row).name for row in window.quick_results.to_list()] == ["other"]  # not the one shown
        _on_logic_thread(window, app, window._quick.accept)
        assert opened == [other]


def _problem(path, line, severity="error"):
    at = Position(line, 1)
    return Fact("diagnostic", Location(path, Range(at, at)), "me", None, f"{path} {line}\nmore", data={"severity": severity})


def test_f4_goes_from_an_error_to_the_next_across_files(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._marks.step_problem(True))
        assert window.status.value == "No problem to go to"
        window.core.facts.replace("me", "a.txt", [_problem("a.txt", 0, "warning"), _problem("a.txt", 2)])
        window.core.facts.replace("me", "b.txt", [_problem("b.txt", 1)])
        app.wait_until(lambda: "2 errors" in window.problem_count.value, 5)

        def at(path, place):
            app.wait_until(lambda: (window.current_path, window.caret_place.value) == (path, place), 5)

        for keys, path, place in (("F4", "a.txt", "Ln 3, Col 2"), ("F4", "b.txt", "Ln 2, Col 2"), ("F4", "a.txt", "Ln 3, Col 2"), ("Shift+F4", "b.txt", "Ln 2, Col 2")):
            app.press_keys([keys])
            at(path, place)
        app.wait_until(lambda: window.status.value == "b.txt 1", 5)


def test_two_files_show_side_by_side_and_together_again(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _on_logic_thread(window, app, lambda: window._move_tab("a.txt"))
        assert window.status.value == "Open another file first: the two then show side by side"
        _on_logic_thread(window, app, lambda: window._open("b.txt"))
        app.wait_until(lambda: window.current_path == "b.txt", 5)
        app.press_keys(["Ctrl+Alt+\\"])
        app.wait_until(lambda: [part.get("panels") for part in window.layout.value.get("parts", [])] == [["a.txt"], ["b.txt"]], 5)
        _on_logic_thread(window, app, lambda: window._move_tab("b.txt"))
        app.wait_until(lambda: sorted(window.layout.value.get("panels", [])) == ["a.txt", "b.txt"], 5)


def test_a_tab_moves_among_the_files_only():
    tools = prism.dock_group("console")
    layout = prism.dock_split(prism.dock_group("a"), tools, vertical=True)
    assert across(layout, "a", ["a"]) is None
    assert across(layout, "gone", ["a"]) is None


def test_the_caret_is_where_it_was_when_the_window_opens_again(folder):
    first = build_window(open_workspace(folder))
    with prism.headless(first, timeout=20) as app:
        _on_logic_thread(first, app, lambda: first._open("a.txt"))
        _on_logic_thread(first, app, lambda: first._documents["a.txt"].set_caret(2, 3))
        app.wait_until(lambda: first.caret_place.value == "Ln 3, Col 4", 5)
    first.close()
    again = build_window(open_workspace(folder))
    try:
        with prism.headless(again, timeout=20) as app:
            app.wait_until(lambda: again.current_path == "a.txt" and again._documents["a.txt"].caret == (2, 3), 5)
    finally:
        again.close()


def test_a_panel_over_the_files_goes_and_comes_back(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _on_logic_thread(window, app, lambda: window._menu_bar._view_chosen("Search"))
        app.wait_until(lambda: window.layout.auto_open == "search", 5)
        app.press_keys(["Ctrl+J"])
        app.wait_until(lambda: window.layout.auto_open == "", 5)
        app.type_text("x")
        app.wait_until(lambda: "x" in window._documents["a.txt"].text, 5)
        app.press_keys(["Ctrl+J"])
        app.wait_until(lambda: window.layout.auto_open == "search", 5)


def test_a_dot_goes_when_what_it_told_is_over(window):
    with prism.headless(window, timeout=20) as app:
        window.core.facts.replace_source("me", {"b.txt": [_problem("b.txt", 0)]})
        app.wait_until(lambda: window.layout.news == ["problems"], 5)
        window.core.facts.replace_source("me", {})
        app.wait_until(lambda: window.layout.news == [], 5)
        run = window.core.output.start("t", channel="build")
        window.core.output.finish(run, "bad", "error")
        _on_logic_thread(window, app, lambda: setattr(window.layout, "auto_open", ""))
        run = window.core.output.start("t", channel="tests")
        window.core.output.finish(run, "ok")
        app.wait_until(lambda: "tests" not in window.layout.news, 5)
