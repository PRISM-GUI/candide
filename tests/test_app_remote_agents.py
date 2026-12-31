"""An agent on another machine, from the "+" of the Agents panel to Keep and Drop, with a fake `ssh` that runs its commands here."""

import os

import prism
import pytest
from ssh_help import make_box
from test_app_agents import _click, _echoed, _on_logic_thread, _send, _shown_tab, window  # noqa: F401  (a fixture)

pytestmark = [
    pytest.mark.timeout(90),
    pytest.mark.skipif(os.name == "nt", reason="the other machine has sh; the fake one is this computer"),
]


@pytest.fixture
def box(window, tmp_path, tmp_path_factory, monkeypatch):  # noqa: F811
    return make_box(tmp_path_factory, monkeypatch, tmp_path)


def _start_there(window, app, place):  # noqa: F811
    _on_logic_thread(window, app, window._agents._plus)
    _on_logic_thread(window, app, lambda: setattr(window.ag_machine, "value", list(window.ag_machine.options)[-1]))
    _on_logic_thread(window, app, lambda: setattr(window.ag_elsewhere, "value", place))
    app.wait_until(lambda: window.ag_elsewhere_show.value, 5)
    assert not window.ag_place_show.value
    _click(window, app, window.ag_start)


def _started_there(window, app, box):  # noqa: F811
    _start_there(window, app, box.place)
    app.wait_until(lambda: _shown_tab(window) is not None, 20)
    [there] = box.worktrees()
    return there


def _holds(file, text):
    try:
        return file.read_text() == text
    except FileNotFoundError:  # git replaces a file by removing it first
        return False


def test_an_agent_elsewhere_is_reviewed_from_here(window, box, tmp_path):  # noqa: F811
    with prism.headless(window, timeout=60) as app:
        there = _started_there(window, app, box)
        assert "on box" in window.ag_header.value
        _send(window, app, "hello")
        app.wait_until(lambda: _echoed(window, "hello"), 15)
        (there / "a.txt").write_text("changed\n")
        (there / "new.txt").write_text("new\n")
        _on_logic_thread(window, app, lambda: window._agents._more_chosen("Review"))
        side = window._review
        app.wait_until(lambda: [file.path for file in side._snapshot.files] == ["a.txt", "new.txt"], 15)
        _on_logic_thread(window, app, lambda: side.drop("a.txt", 0))
        app.wait_until(lambda: _holds(there / "a.txt", "one\n"), 15)
        app.wait_until(lambda: [file.path for file in side._snapshot.files] == ["new.txt"], 15)
        _on_logic_thread(window, app, lambda: side.keep("new.txt", 0))
        app.wait_until(lambda: (tmp_path / "new.txt").exists() and side._snapshot.files == (), 15)


def test_a_lost_connection_is_continued_from_the_menu(window, box):  # noqa: F811
    with prism.headless(window, timeout=60) as app:
        _started_there(window, app, box)
        _send(window, app, "hello")
        app.wait_until(lambda: _echoed(window, "hello"), 15)
        box.cut()
        app.wait_until(lambda: "connection to box was lost" in window.ag_transcript.text, 15)
        box.back()
        _on_logic_thread(window, app, lambda: window._agents._more_chosen("Continue"))
        app.wait_until(lambda: "first answer" in window.ag_transcript.text, 20)
        assert len(window._agents._views) == 1 and "on box" in window.ag_header.value
        _on_logic_thread(window, app, window._agents._plus)
        assert box.place in window.ag_machine.options


def test_a_machine_that_refuses_says_why_in_the_form(window, box):  # noqa: F811
    with prism.headless(window, timeout=60) as app:
        _start_there(window, app, "-oProxyCommand=x:/tmp")
        app.wait_until(lambda: "not a machine's name" in window.ag_elsewhere_note.value, 5)
        assert window.ag_popup.open and not (box.folder / "calls.jsonl").exists()
        box.refuse("Permission denied (publickey).")
        _on_logic_thread(window, app, lambda: setattr(window.ag_elsewhere, "value", box.place))
        _click(window, app, window.ag_start)
        app.wait_until(lambda: "has to work without one" in window.ag_elsewhere_note.value, 15)
        assert window.ag_popup.open and window.ag_elsewhere.value == box.place and _shown_tab(window) is None
