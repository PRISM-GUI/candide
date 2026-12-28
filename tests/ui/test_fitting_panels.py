"""Panels that only show in a project with a language they are for."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

ALL = {"console", "debug", "symbol_graph"}


def _window(tmp_path, *files):
    for name in files:
        (tmp_path / name).write_text("")
    return build_window(open_workspace(tmp_path))


def _hidden(window):
    return ALL - {name for name, _title, _build in window.core.panels.entries()}


@pytest.mark.parametrize("files, hidden", [
    (["blink.ino"], ALL), (["paper.tex"], ALL), (["a.py"], set()), (["a.ipynb"], set()), (["a.cpp"], {"console"}),
])  # fmt: skip
def test_a_project_has_the_panels_of_its_languages(tmp_path, files, hidden):
    window = _window(tmp_path, *files)
    try:
        assert _hidden(window) == hidden and hidden <= set(window.layout.closed)
        assert window.debug_menu_there.value == ("debug" not in hidden)
    finally:
        window.close()


def test_they_come_with_the_first_file_or_when_something_shows_them(tmp_path):
    window = _window(tmp_path, "blink.ino")
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: window._reveal_panel("debug"))
            app.wait_until(lambda: _hidden(window) == ALL - {"debug"} and "debug" not in window.layout.closed, 5)
            (tmp_path / "a.py").write_text("x = 1\n")
            app.wait_until(lambda: not _hidden(window), 10)
    finally:
        window.close()


def test_a_panel_that_was_only_folded_goes_when_nothing_needs_it_and_one_docked_stays(tmp_path):
    window = _window(tmp_path, "blink.ino", "a.py")
    window._kept_layout.save_layout()
    window.close()
    (tmp_path / "a.py").unlink()
    window = _window(tmp_path)
    try:
        assert _hidden(window) == ALL
        saved = json.loads((window.core.persist_dir / "layout.kept").read_text())
        folded = [entry for entry in saved["auto_hidden"] if entry["name"] != "console"]
        layout = {"panels": [], "active": 0, "vertical": True, "sizes": [0.7, 0.3], "parts": [saved["layout"], {"panels": ["console"], "active": 0, "vertical": False, "sizes": [], "parts": []}]}
        window.close()
        (window.core.persist_dir / "layout.kept").write_text(json.dumps({**saved, "layout": layout, "auto_hidden": folded}))
        window = _window(tmp_path)
        assert _hidden(window) == ALL - {"console"}
    finally:
        window.close()


def test_what_has_nothing_to_say_yet_waits(tmp_path):
    """Nothing prints in Output before a tool does, nor in the debugger's console before a program is debugged."""
    window = _window(tmp_path, "a.py")
    waits = lambda: {"build", "debug_console", "scripting"} & {*window.core.panels.held_back}
    try:
        with prism.headless(window, timeout=20) as app:
            assert waits() == {"build", "debug_console", "scripting"}
            run = window.core.output.start("uv sync", "build", tmp_path)
            app.wait_until(lambda: waits() == {"debug_console", "scripting"} and window.layout.auto_open == "build", 5)
            window.core.output.finish(run, "done")
            window._post(lambda: window._menu_bar._view_chosen("Candide Console"))
            app.wait_until(lambda: waits() == {"debug_console"} and window.layout.auto_open == "scripting", 5)
    finally:
        window.close()
