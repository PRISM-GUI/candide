"""Run > Find Memory Errors, in the window: what is asked, and the way back once the tests ran elsewhere. Nothing is built."""

import concurrent.futures
from types import SimpleNamespace

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui import find_errors_window
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    monkeypatch.setattr(window._meson, "has_folder", lambda _again: True)
    monkeypatch.setattr(window, "_executables", lambda: ["prog"])
    monkeypatch.setattr(find_errors_window.programs, "find", lambda name, outside=(): f"/usr/bin/{name}")
    yield window
    window.close()


def test_what_is_watched_is_asked_and_the_way_back_offered(window, monkeypatch, tmp_path):
    ran, folder = [], SimpleNamespace(name="build", path=tmp_path / "build", compile_commands=None)

    def run(command, /, worker=None, **given):
        ran.append((command, *given.values()))
        if command == "meson.find_errors":
            folder.name = "build-memory"
        done = concurrent.futures.Future()
        done.set_result("done")
        return done

    monkeypatch.setattr(window, "_run_command", run)
    monkeypatch.setattr(type(window.core.workspace), "active_build", property(lambda _workspace: folder, lambda _workspace, _folder: None), raising=False)
    with prism.headless(window, timeout=20) as app:

        def choose(row):
            _on_logic_thread(window, app, lambda: window._run_chosen("Find Memory Errors\u2026"))
            _on_logic_thread(window, app, lambda: window._quick.choices[row][1]())

        choose(0)
        app.wait_until(lambda: window.of_there.value and window.of_yes.text == "Back to build", 10)
        _on_logic_thread(window, app, window._offers._accept)
        choose(-1)
        app.wait_until(lambda: len(ran) == 3, 10)
        assert ran == [("meson.find_errors", "memory"), ("meson.select", "build"), ("run.find_errors", "prog")]


@pytest.fixture
def go_window(tmp_path, monkeypatch):
    (tmp_path / "go.mod").write_text("module example.com/demo\n\ngo 1.21\n")
    (tmp_path / "main.go").write_text("package main\n\nfunc main() {}\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    monkeypatch.setattr(window, "_executables", lambda: ["prog"])
    monkeypatch.setattr(find_errors_window.programs, "find", lambda name, outside=(): f"/usr/bin/{name}")
    yield window
    window.close()


def test_a_go_project_watches_its_tests_for_races(go_window, monkeypatch):
    window, ran = go_window, []

    def run(command, /, worker=None, **given):
        ran.append((command, *given.values()))
        done = concurrent.futures.Future()
        done.set_result("done")
        return done

    monkeypatch.setattr(window, "_run_command", run)
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window._menu_bar.needs()["find_errors"], 10)
        _on_logic_thread(window, app, lambda: window._run_chosen("Find Memory Errors\u2026"))
        app.wait_until(lambda: ran == [("go.find_races",)], 10)
        assert window._quick.choices is None


@pytest.fixture
def cargo_window(tmp_path, monkeypatch):
    (tmp_path / "Cargo.toml").write_text("[package]\nname = \"demo\"\nversion = \"0.1.0\"\nedition = \"2021\"\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/lib.rs").write_text("pub fn add(a: i32, b: i32) -> i32 {\n    a + b\n}\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    monkeypatch.setattr(window, "_executables", lambda: [])
    yield window
    window.close()


def test_a_rust_project_runs_its_tests_in_miri(cargo_window, monkeypatch):
    window, ran = cargo_window, []

    def run(command, /, worker=None, **given):
        ran.append((command, *given.values()))
        done = concurrent.futures.Future()
        done.set_result("done")
        return done

    monkeypatch.setattr(window, "_run_command", run)
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window._menu_bar.needs()["find_errors"], 10)
        _on_logic_thread(window, app, lambda: window._run_chosen("Find Memory Errors\u2026"))
        app.wait_until(lambda: ran == [("cargo.find_errors",)], 10)
        assert window._quick.choices is None


def test_a_folder_that_is_not_trusted_is_asked_about_first(window, monkeypatch, tmp_path):
    asked = []
    Trust().distrust(tmp_path)
    monkeypatch.setattr(window._git, "ask_trust", lambda: asked.append(1))
    monkeypatch.setattr(window, "_run_command", lambda *_a, **_k: pytest.fail("nothing of the project may run"))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._watched_runs.check_tests("memory"))
        _on_logic_thread(window, app, lambda: window._watched_runs.check_program("prog"))
        _on_logic_thread(window, app, lambda: window._watched_runs.check_test("one"))
        assert asked == [1, 1, 1]
