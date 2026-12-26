"""Build > Check the Code for a project that Meson builds: which files is asked, and clang-tidy is installed on the way."""

import concurrent.futures

import prism
import pytest

from candide.app import build_window
from candide.core import clang_tidy
from candide.core.core import open_workspace
from candide.core.trust import Trust
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


def test_which_files_is_asked_once_the_program_is_there(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    (tmp_path / "a.cpp").write_text("int a;\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran, there = [], []

    def run(command, /, worker=None, **given):
        ran.append((command, given.get("files")))
        if command == "cpp.install_clang_tidy":
            there.append("/usr/bin/clang-tidy")
        done = concurrent.futures.Future()
        done.set_result("done")
        return done

    monkeypatch.setattr(clang_tidy, "program", lambda _root: there[0] if there else None)
    monkeypatch.setattr(window, "_run_command", run)
    monkeypatch.setattr(window._meson, "has_folder", lambda _again: True)
    try:
        with prism.headless(window, timeout=20) as app:
            _on_logic_thread(window, app, lambda: window._open("a.cpp"))
            window._git.changed = ["b.cpp", "notes.md"]
            _on_logic_thread(window, app, lambda: window._build_chosen("Check the Code"))
            app.wait_until(lambda: window.of_there.value and "clang-tidy" in window.of_text.value, 10)
            _on_logic_thread(window, app, window._offers._accept)
            app.wait_until(lambda: window.quick_open.open, 10)
            rows = window._quick.choices
            assert [label for label, _act in rows] == ["The files changed since the last commit (1)", "a.cpp", "The whole project: seconds for each file"]
            for _label, act in rows:
                _on_logic_thread(window, app, act)
            assert ran == [("cpp.install_clang_tidy", None), ("meson.check", ["b.cpp"]), ("meson.check", ["a.cpp"]), ("meson.check", None)]
    finally:
        window.close()
