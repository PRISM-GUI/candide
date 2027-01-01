"""What the Start tab says of the project."""

import subprocess
import threading

import prism
import pytest

from candide.app import build_window
from candide.core import setup
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.ui import panel_icons
from candide.ui.action_lines import Line
from candide.ui.start_tab import START_KEY


@pytest.fixture
def missing(monkeypatch):
    checks = []
    monkeypatch.setattr(setup, "checks", lambda *_a, **_k: list(checks))
    return checks


def _rows(window) -> dict[str, str]:
    return {line.text: line.note for line in window._start.found.lines}


def _click(window, text: str) -> None:
    """On the widget of that line."""
    found = window._start.found
    found._links[[line.text for line in found.lines].index(text)].value += 1


def _open(folder):
    return build_window(open_workspace(folder))


def test_a_plain_folder_has_no_summary(tmp_path, missing):
    Trust().trust(tmp_path)
    window = _open(tmp_path)
    try:
        assert _rows(window) == {}
        assert [section.lines != [] for section in (window._start.found, window._start.do, window._start.files)] == [False, True, False]
    finally:
        window.close()


def test_a_build_folder_is_asked_for_then_named(tmp_path, missing):
    Trust().trust(tmp_path)
    (tmp_path / "meson.build").write_text("project('demo', 'c')\n")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            assert _rows(window)["Meson"] == "no build folder: set one up"
            _click(window, "Meson")
            app.wait_until(lambda: window.setup_popup.open, 10)
            folder = BuildFolder(tmp_path / "build", "build", None, [])
            window._post(lambda: window.core.workspace.set_active_build(folder))
            app.wait_until(lambda: _rows(window)["Meson"] == "builds in build", 10)
    finally:
        window.close()


def test_a_python_project_without_an_environment_offers_to_make_one(tmp_path, missing):
    Trust().trust(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '1'\n")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            assert _rows(window)["Python"] == "no environment: make one"
            _click(window, "Python")
            app.wait_until(lambda: window.py_popup.open, 10)
    finally:
        window.close()


def test_an_untrusted_repository_says_what_is_off(tmp_path, missing):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            text = "Git, GitHub and agents are off"
            assert _rows(window)[text] == "trust this folder to use them"
            window._post(lambda: setattr(window.trust_popup, "open", False))
            app.wait_until(lambda: not window.trust_popup.open, 10)
            _click(window, text)
            app.wait_until(lambda: window.trust_popup.open, 10)
    finally:
        window.close()


def test_what_is_not_installed_is_named_until_it_is_there(tmp_path, missing):
    Trust().trust(tmp_path)
    missing.append(setup.Check("CMake", "Builds this project", needed=True))
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: _rows(window) == {"Not installed": "CMake"}, 10)
            _click(window, "Not installed")
            app.wait_until(lambda: window.su_popup.open, 10)
            missing.clear()
            window.su_again.value += 1
            app.wait_until(lambda: not window._start.found.lines, 10)
    finally:
        window.close()


def test_the_start_page_opens_beside_the_files_and_its_lines_say_what_they_do(tmp_path, missing):
    Trust().trust(tmp_path)
    (tmp_path / "a.txt").write_text("a")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: window._open("a.txt"))
            app.wait_until(lambda: window.current_file.value == "a.txt", 10)
            window.start_button.value += 1
            app.wait_until(lambda: window.current_file.value == START_KEY, 10)
            app.wait_until(lambda: [line.text for line in window._start.files.lines] == ["a.txt"], 10)
            window._start.files._links[0].value += 1
            app.wait_until(lambda: window.current_file.value == "a.txt", 10)
            assert window.open_files.to_list() == ["a.txt", START_KEY]
            window._menu_bar._view_chosen("Start Page")
            app.wait_until(lambda: window.current_file.value == START_KEY, 10)
        assert {"Start", "Start here", "Go to File", "Recent files"} <= set(prism._texts(window))
    finally:
        window.close()


def test_a_project_nobody_opened_yet_names_the_files_to_begin_with(tmp_path, missing):
    (tmp_path / "README.md").write_text("# Lift")
    (tmp_path / "main.py").write_text("print()")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            files = window._start.files
            app.wait_until(lambda: (files.title.value, [line.text for line in files.lines]) == ("Files to begin with", ["README.md", "main.py"]), 10)
            files._links[1].value += 1
            app.wait_until(lambda: window.current_file.value == "main.py", 10)
            app.wait_until(lambda: (files.title.value, [line.text for line in files.lines]) == ("Recent files", ["main.py"]), 10)
    finally:
        window.close()


def test_the_files_to_begin_with_are_not_read_on_the_windows_thread(tmp_path, missing, monkeypatch):
    read = []
    monkeypatch.setattr("candide.ui.start_tab.first_files", lambda _root: (read.append(threading.current_thread().name), ["main.py"])[1])
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: [line.text for line in window._start.files.lines] == ["main.py"], 10)
    finally:
        window.close()
    assert read and all(name.startswith("candide-command") for name in read)


def test_the_lines_follow_what_there_is(tmp_path, missing):
    opened = []
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            files = window._start.files
            app.wait_until(lambda: files.title.value == "Files to begin with", 10)  # the window's own come from a worker: after them
            window._post(lambda: files.show([Line(name, "", panel_icons.FILES, opened.append) for name in ("one.py", "two.c", "three.md")]))
            app.wait_until(lambda: len(files._places.to_list()) == 3, 10)
            window._post(lambda: files.show([Line("two.c", "src", panel_icons.FILES, lambda: opened.append("two.c"))]))
            app.wait_until(lambda: len(files._places.to_list()) == 1, 10)
            files._links[0].value += 1
            app.wait_until(lambda: opened == ["two.c"], 10)
        shown = prism._texts(window)
        assert {"two.c", "src"} <= set(shown) and "three.md" not in shown
    finally:
        window.close()
