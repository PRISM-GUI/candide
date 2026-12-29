"""Reviewing an agent's worktree session file by file, in a headless window."""

import os
import subprocess

import prism
import pytest

from plugins.test_notebook_review import _text as notebook_text
from test_app_agents import _click, _on_logic_thread, _start_session, window  # noqa: F401

from candide.core.files import when_not_read
from candide.ui import menus

pytestmark = pytest.mark.timeout(60)


def _lf(text):
    """Windows writes these tests' files with its own line endings."""
    return text.replace("\r\n", "\n")


def _key(running, path):
    return f"review:{running.id}:{path}"


def _review(window, app, running, first):
    _on_logic_thread(window, app, lambda: window._review.start(running.id))
    app.wait_until(lambda: _key(running, first) in window.open_files.to_list(), 15)
    return window._review.documents[_key(running, first)]


def _header(window, app, running, path, tag, word):
    key = _key(running, path)
    _on_logic_thread(window, app, lambda: window._review.header_clicked(key, tag, word))


def _labels(window):
    rows = window.rv_rows_source
    return [rows.label(i) for i in range(rows.root_count())]


def test_review_opens_the_first_changed_file(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "b.txt").write_text("bee\n")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        app.wait_until(lambda: document.phantom_lines, 10)
        assert window._tab_title(_key(running, "a.txt")) == "± a.txt"
        assert _lf(document.text) == "one\nTWO\n"
        assert document.phantom_lines == [(1, "header", ["Keep", "Drop"], 0)]
        assert document.line_changes == [(1, 1, "added")]
        assert document.line_changes_tinted
        assert window.rv_active.value
        assert _labels(window) == ["a.txt (1)", "b.txt (1)"]


def test_header_click_keep_applies_and_refreshes(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        _review(window, app, running, "a.txt")
        _header(window, app, running, "a.txt", 0, "Keep")
        app.wait_until(lambda: _key(running, "b.txt") in window.open_files.to_list(), 15)
        assert (root / "a.txt").read_text() == "one\nTWO\n"
        assert _key(running, "a.txt") not in window.open_files.to_list()
        assert _labels(window) == ["b.txt (1)"]


def test_header_click_drop(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        _review(window, app, running, "a.txt")
        _header(window, app, running, "a.txt", 0, "Drop")
        app.wait_until(lambda: window.rv_done.value, 15)
        assert (running.worktree.path / "a.txt").read_text() == "one\n"
        assert (root / "a.txt").read_text() == "one\n"
        assert _labels(window) == []


def test_keep_refused_when_user_file_unsaved(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _on_logic_thread(window, app, lambda: window._modified.add("a.txt"))
        _review(window, app, running, "a.txt")
        _header(window, app, running, "a.txt", 0, "Keep")
        assert window.status.value == "save or close a.txt first"
        assert (root / "a.txt").read_text() == "one\n"
        assert _labels(window) == ["a.txt (1)"]


def test_all_reviewed_offers_discard(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        _review(window, app, running, "a.txt")
        assert not window.rv_done.value
        _header(window, app, running, "a.txt", 0, "Keep")
        app.wait_until(lambda: window.rv_done.value, 15)
        assert window.rv_done_text.value == "All reviewed"
        _click(window, app, window.rv_discard)
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        assert running.worktree.branch in window.ag_discard_text.value
        _click(window, app, window.ag_discard_yes)
        app.wait_until(lambda: not running.worktree.path.exists(), 15)


def test_saving_the_review_tab_refreshes_changes(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        agent_file = running.worktree.path / "a.txt"
        agent_file.write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        assert window.current_file.value == _key(running, "a.txt")
        _on_logic_thread(window, app, lambda: document.set_text("zero\none\nTWO\n"))
        _on_logic_thread(window, app, window._save)
        app.wait_until(lambda: _labels(window) == ["a.txt (2)"], 15)
        assert agent_file.read_text() == "zero\none\nTWO\n"
        app.wait_until(lambda: len(document.phantom_lines) == 2, 10)
        assert document.phantom_lines == [
            (0, "header", ["Keep", "Drop"], 0),
            (2, "header", ["Keep", "Drop"], 1),
        ]


def test_deleted_file_tab_shows_removed_lines(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").unlink()
        document = _review(window, app, running, "a.txt")
        app.wait_until(lambda: document.phantom_lines, 10)
        assert document.text == ""
        assert document.phantom_lines == [
            (0, "header", ["Keep", "Drop"], 0),
            (0, "removed", ["one"], 0),
        ]
        assert window._review.read_only(_key(running, "a.txt"))


def test_a_binary_file_has_row_actions_and_no_tab(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.bin").write_bytes(b"\0\1\2")
        _review(window, app, running, "a.txt")
        assert _key(running, "b.bin") not in window.open_files.to_list()
        assert window.rv_rows_source.actions(1) == ["K", "D"]
        _on_logic_thread(window, app, lambda: window.rv_rows_source.run_action(1, 0))
        app.wait_until(lambda: (root / "b.bin").exists(), 15)
        assert (root / "b.bin").read_bytes() == b"\0\1\2"


def _edit_review(window, app, document, text):
    _on_logic_thread(window, app, lambda: document.set_text(text))
    _on_logic_thread(window, app, lambda: None)


def test_keep_all_refused_while_a_review_tab_is_unsaved(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _on_logic_thread(window, app, window._review.keep_all)
        assert window.status.value == "save the review of a.txt first"
        assert (root / "a.txt").read_text() == "one\n"
        assert document.text == "one\nTWO fixed\n"


def _close_tab(window, app, key):
    names = window.open_files.to_list()
    _on_logic_thread(window, app, lambda: window.open_files.erase(names.index(key)))
    _on_logic_thread(window, app, lambda: None)


def test_closing_an_unsaved_review_tab_keeps_its_edits(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        key = _key(running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _on_logic_thread(window, app, window._close_saved)
        assert key in window.open_files.to_list()
        _close_tab(window, app, key)
        assert key not in window.open_files.to_list()
        assert "unsaved edits" in window.status.value
        _on_logic_thread(window, app, lambda: window.rv_rows_source.activate(0))
        app.wait_until(lambda: key in window.open_files.to_list(), 10)
        assert window._review.documents[key].text == "one\nTWO fixed\n"


@pytest.mark.skipif(os.name == "nt", reason="chmod does not stop writes on Windows")
def test_a_failed_save_keeps_the_edits(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        folder = running.worktree.path
        (folder / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _on_logic_thread(window, app, lambda: setattr(window.status, "value", ""))
        folder.chmod(0o555)
        try:
            _on_logic_thread(window, app, window._save)
            app.wait_until(lambda: window.status.value != "", 15)
        finally:
            folder.chmod(0o755)
        assert document.text == "one\nTWO fixed\n"
        _on_logic_thread(window, app, window._review.keep_all)
        assert window.status.value == "save the review of a.txt first"


def test_discarding_the_reviewed_session_ends_the_review(window):
    from test_app_agents import _choose

    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        _review(window, app, running, "a.txt")
        _choose(window, app, "Discard")
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        _click(window, app, window.ag_discard_yes)
        app.wait_until(lambda: not window.rv_active.value, 10)
        assert _key(running, "a.txt") not in window.open_files.to_list()


def test_closing_the_reviewed_session_ends_the_review(window):
    from test_app_agents import _choose

    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _choose(window, app, "Close")
        app.wait_until(lambda: not window.rv_active.value, 10)
        assert _key(running, "a.txt") not in window.open_files.to_list()
        assert "a.txt" in window.status.value


def test_a_leftover_worktree_can_be_reviewed(window):
    from candide.agents import worktree

    root = window.core.workspace.root
    wt = worktree.create(root, "fake")
    (wt.path / "a.txt").write_text("one\nTWO\n")
    key = f"review:{wt.name}:a.txt"
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents.start)
        app.wait_until(lambda: window.ag_has_left.value, 10)
        assert window.ag_left_source.actions(0)[-1] == "R"
        _on_logic_thread(window, app, lambda: window.ag_left_source.run_action(0, 2))
        app.wait_until(lambda: key in window.open_files.to_list(), 15)
        _on_logic_thread(window, app, lambda: window._review.header_clicked(key, 0, "Keep"))
        app.wait_until(lambda: when_not_read((root / "a.txt").read_text) == "one\nTWO\n", 15)


def _command(window, app, name):
    window.core.commands.run(name)
    _on_logic_thread(window, app, lambda: None)


def _caret(window, app, document, block):
    _on_logic_thread(window, app, lambda: document.set_caret(block, 0))


def _two_changes(window, app):
    """a.txt "one" becomes "zero / one / TWO": a change above "one" (block 0), one below (block 2)."""
    running = _start_session(window, app, "worktree")
    (running.worktree.path / "a.txt").write_text("zero\none\nTWO\n")
    document = _review(window, app, running, "a.txt")
    app.wait_until(lambda: len(document.phantom_lines) == 2, 10)
    return running, document


def test_review_commands_act_on_the_change_at_the_caret(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running, document = _two_changes(window, app)
        _caret(window, app, document, 2)
        _command(window, app, "review.keep")
        app.wait_until(lambda: when_not_read((root / "a.txt").read_text) == "one\nTWO\n", 15)
        app.wait_until(lambda: _labels(window) == ["a.txt (1)"], 15)
        _caret(window, app, document, 0)
        _command(window, app, "review.drop")
        app.wait_until(lambda: window.rv_done.value, 15)
        assert (running.worktree.path / "a.txt").read_text() == "one\nTWO\n"


def test_review_commands_need_a_review_tab(window):
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _command(window, app, "review.keep")
        assert window.status.value == "open a review tab first"


def test_next_and_previous_move_the_caret(window):
    with prism.headless(window, timeout=30) as app:
        _, document = _two_changes(window, app)
        _caret(window, app, document, 0)
        _command(window, app, "review.next")
        assert document.caret[0] == 2
        _command(window, app, "review.next")
        assert document.caret[0] == 2
        assert window.status.value == "no change below the caret"
        _command(window, app, "review.previous")
        assert document.caret[0] == 0


def _set_busy(window, app, running, busy):
    _on_logic_thread(window, app, lambda: setattr(window._agents._views[running.id], "busy", busy))


def test_drop_refused_while_agent_works(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        agent_file = running.worktree.path / "a.txt"
        agent_file.write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _set_busy(window, app, running, True)
        _header(window, app, running, "a.txt", 0, "Drop")
        assert window.status.value == "the agent is working"
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _on_logic_thread(window, app, window._save)
        assert window.status.value == "the agent is working"
        _on_logic_thread(window, app, lambda: None)
        assert agent_file.read_text() == "one\nTWO\n"
        assert _labels(window) == ["a.txt (1)"]


def test_turn_end_refreshes_the_review(window):
    from candide.agents.events import TurnEnded

    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        _review(window, app, running, "a.txt")
        _set_busy(window, app, running, True)
        (running.worktree.path / "b.txt").write_text("bee\n")
        _on_logic_thread(window, app, lambda: window._agents._event(running.id, TurnEnded("end_turn")))
        app.wait_until(lambda: _labels(window) == ["a.txt (1)", "b.txt (1)"], 15)
        assert not window._agents._views[running.id].busy


def test_keep_all_reports_conflicts(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("uno\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        (root / "a.txt").write_text("eins\n")
        _review(window, app, running, "a.txt")
        _command(window, app, "review.keep_all")
        app.wait_until(lambda: window.status.value.startswith("kept"), 15)
        assert window.status.value == "kept 1 change; left: a.txt (conflict)"
        assert (root / "b.txt").read_text() == "bee\n"
        assert (root / "a.txt").read_text() == "eins\n"


def test_no_key_of_the_menus_means_two_things():
    keys = [item.key for item in menus.items() if item.key]
    assert len([item for item in menus.flat(menus.GIT_MENU) if item.key]) == 11
    assert len(keys) == len(set(keys))


def test_drop_change_key_is_not_a_desktop_shortcut():
    assert menus.default_keys()["review.drop"] == "Ctrl+Alt+R"


def test_starting_another_review_keeps_unsaved_edits(window):
    with prism.headless(window, timeout=30) as app:
        first = _start_session(window, app, "worktree")
        (first.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, first, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        second = _start_session(window, app, "worktree")
        (second.worktree.path / "a.txt").write_text("one\nTRE\n")
        _on_logic_thread(window, app, lambda: window._review.start(second.id))
        assert window.status.value == "save the review of a.txt first"
        assert _key(first, "a.txt") in window.open_files.to_list()
        assert window._review.documents[_key(first, "a.txt")].text == "one\nTWO fixed\n"
        assert window.rv_title.value == f"Review of {first.worktree.branch}"


def test_a_kept_buffer_whose_file_left_the_list_does_not_block_keep_all(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        document = _review(window, app, running, "a.txt")
        key = _key(running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _close_tab(window, app, key)
        (running.worktree.path / "a.txt").write_text("one\n")
        _on_logic_thread(window, app, window._review.refresh)
        app.wait_until(lambda: _labels(window) == ["b.txt (1)"], 15)
        _on_logic_thread(window, app, window._review.keep_all)
        app.wait_until(lambda: window.status.value.startswith("kept"), 15)
        assert (root / "b.txt").read_text() == "bee\n"
        assert window._review.documents[key].text == "one\nTWO fixed\n"


def test_saving_a_stale_review_tab_keeps_the_agents_later_edits(window):
    from candide.agents.events import TurnEnded

    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        agent_file = running.worktree.path / "a.txt"
        agent_file.write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _set_busy(window, app, running, True)
        agent_file.write_text("one\nTWO\nTHREE\n")
        turn_ended = TurnEnded("end_turn")
        _on_logic_thread(window, app, lambda: window._agents._event(running.id, turn_ended))
        _on_logic_thread(window, app, lambda: setattr(window.status, "value", ""))
        _on_logic_thread(window, app, window._save)
        app.wait_until(lambda: window.status.value != "", 15)
        assert window.status.value == (
            "the agent changed this file since; copy your edits, then choose Discard edits in the tab's menu"
        )
        assert agent_file.read_text() == "one\nTWO\nTHREE\n"
        assert document.text == "one\nTWO fixed\n"
        assert window._review.is_unsaved(_key(running, "a.txt"))


def test_discard_edits_shows_the_agents_file_again(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        agent_file = running.worktree.path / "a.txt"
        agent_file.write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _edit_review(window, app, document, "one\nTWO fixed\n")
        agent_file.write_text("one\nTWO\nTHREE\n")
        key = _key(running, "a.txt")
        _on_logic_thread(window, app, lambda: window._tab_menu_chosen(key, "Discard edits"))
        app.wait_until(lambda: _lf(document.text) == "one\nTWO\nTHREE\n", 15)
        assert not window._review.is_unsaved(key)
        assert agent_file.read_text() == "one\nTWO\nTHREE\n"


def test_merge_refused_after_a_keep_points_to_keep_all(window):
    from test_app_agents import _choose, _rows

    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        _review(window, app, running, "a.txt")
        _header(window, app, running, "a.txt", 0, "Keep")
        app.wait_until(lambda: _labels(window) == ["b.txt (1)"], 15)
        _choose(window, app, "Merge")
        app.wait_until(lambda: any("uncommitted changes in" in row for row in _rows(window)), 15)
        [refusal] = [row for row in _rows(window) if "uncommitted changes in" in row]
        assert "Keep all" in refusal


def test_an_unsaved_review_tab_keeps_its_headers_on_refresh(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        app.wait_until(lambda: document.phantom_lines, 10)
        _on_logic_thread(window, app, lambda: document.replace((0, 0), (0, 0), "new\n"))
        _on_logic_thread(window, app, lambda: None)
        assert document.phantom_lines == [(2, "header", ["Keep", "Drop"], 0)]
        moved = document.line_changes
        (running.worktree.path / "b.txt").write_text("bee\n")
        _on_logic_thread(window, app, window._review.refresh)
        app.wait_until(lambda: _labels(window) == ["a.txt (1)", "b.txt (1)"], 15)
        _on_logic_thread(window, app, lambda: None)
        assert document.phantom_lines == [(2, "header", ["Keep", "Drop"], 0)]
        assert document.line_changes == moved


def _hold_the_worker(window):
    import threading

    gate = threading.Event()
    window._runner.submit(gate.wait)
    return gate


def test_a_keep_says_when_the_users_buffer_was_modified_meanwhile(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _review(window, app, running, "a.txt")
        gate = _hold_the_worker(window)
        _header(window, app, running, "a.txt", 0, "Keep")
        _on_logic_thread(window, app, lambda: window._modified.add("a.txt"))
        gate.set()
        app.wait_until(lambda: when_not_read((root / "a.txt").read_text) == "one\nTWO\n", 15)
        app.wait_until(lambda: "unsaved" in window.status.value, 15)
        assert window.status.value == "kept into a.txt on disk; its unsaved edits do not include it"


def test_keep_all_says_when_a_users_buffer_was_modified_meanwhile(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        (running.worktree.path / "b.txt").write_text("bee\n")
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _review(window, app, running, "a.txt")
        gate = _hold_the_worker(window)
        _command(window, app, "review.keep_all")
        _on_logic_thread(window, app, lambda: window._modified.add("a.txt"))
        gate.set()
        app.wait_until(lambda: (root / "b.txt").exists(), 15)
        app.wait_until(lambda: "unsaved" in window.status.value, 15)
        assert window.status.value == "kept 2 changes; kept into a.txt on disk; its unsaved edits do not include it"


def test_merge_hint_holds_when_the_users_own_edits_block_merge():
    from candide.ui.agents_window import merge_message

    message = merge_message("uncommitted changes in: a.txt", True)
    assert "Keep all" in message
    assert "kept" not in message


def _two_files(window, app):
    """a.txt "one" becomes "one / TWO" (a change at block 1); b.txt is new (a change at block 0)."""
    running = _start_session(window, app, "worktree")
    (running.worktree.path / "a.txt").write_text("one\nTWO\n")
    (running.worktree.path / "b.txt").write_text("bee\n")
    document = _review(window, app, running, "a.txt")
    app.wait_until(lambda: document.phantom_lines, 10)
    return running, document


def test_next_change_goes_on_to_the_next_file(window):
    with prism.headless(window, timeout=30) as app:
        running, document = _two_files(window, app)
        _caret(window, app, document, 1)
        _command(window, app, "review.next")
        assert window.current_file.value == _key(running, "b.txt")
        assert window._review.documents[_key(running, "b.txt")].caret[0] == 0
        _command(window, app, "review.next")
        assert window.current_file.value == _key(running, "b.txt")
        assert window.status.value == "no change below the caret"
        _command(window, app, "review.previous")
        assert window.current_file.value == _key(running, "a.txt")
        assert document.caret[0] == 1
        _command(window, app, "review.previous")
        assert window.current_file.value == _key(running, "a.txt")
        assert window.status.value == "no change above the caret"


def test_a_review_key_round_trips_any_label_and_path():
    from candide.ui.review_window import path_of, review_key

    for label in (3, "a:b", "a%3Ab", "fake-1"):
        for path in ("a.txt", "d:/c:d.txt"):
            assert path_of(review_key(label, path)) == path
    assert review_key("a:b", "c") != review_key("a", "b:c")
    assert review_key("a:b", "c") != review_key("a%3Ab", "c")


def test_a_real_turn_blocks_drop_and_save_then_refreshes_the_review(window):
    from test_app_agents import _send

    with prism.headless(window, timeout=40) as app:
        running = _start_session(window, app, "worktree")
        agent_file = running.worktree.path / "a.txt"
        agent_file.write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert window._agents.is_busy(running.id)
        _header(window, app, running, "a.txt", 0, "Drop")
        assert window.status.value == "the agent is working"
        _edit_review(window, app, document, "one\nTWO fixed\n")
        _on_logic_thread(window, app, window._save)
        assert window.status.value == "the agent is working"
        (running.worktree.path / "b.txt").write_text("bee\n")
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: _labels(window) == ["a.txt (1)", "b.txt (1)"], 15)
        assert not window._agents.is_busy(running.id)
        assert agent_file.read_text() == "one\nTWO\n"


def test_the_keep_key_keeps_the_change_at_the_caret(window):
    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "a.txt").write_text("one\nTWO\n")
        document = _review(window, app, running, "a.txt")
        app.wait_until(lambda: document.phantom_lines, 10)
        _caret(window, app, document, 1)
        app.press_keys(["Ctrl+Alt+K"])
        app.wait_until(lambda: when_not_read((root / "a.txt").read_text) == "one\nTWO\n", 15)


def test_a_notebook_is_reviewed_by_its_cells(window):
    root = window.core.workspace.root
    book = notebook_text(("code", "a = 1"), ("code", "b", "1"))
    (root / "n.ipynb").write_text(book, newline="\n")
    for words in (["add", "n.ipynb"], ["commit", "-qm", "a notebook"]):
        subprocess.run(["git", "-C", root, *words], check=True)
    new = notebook_text(("code", "a = 2"), ("code", "b", "3"))
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        (running.worktree.path / "n.ipynb").write_text(new, newline="\n")
        document = _review(window, app, running, "n.ipynb")
        app.wait_until(lambda: document.phantom_lines, 10)
        assert [words for _, _, words, _ in document.phantom_lines] == [["Keep", "Drop"], ["a = 1"], ["results of cell 2", "Keep", "Drop"]]
        assert "a = 2" in document.text.split("\n") and document.folds
        assert window._review.read_only(_key(running, "n.ipynb")) and not window._review.is_unsaved(_key(running, "n.ipynb"))
        _header(window, app, running, "n.ipynb", 1, "Drop")
        app.wait_until(lambda: len(document.phantom_lines) == 2, 15)
        _header(window, app, running, "n.ipynb", 0, "Keep")
        app.wait_until(lambda: window.rv_done.value, 15)
        assert (root / "n.ipynb").read_text() == notebook_text(("code", "a = 2"), ("code", "b", "1"))
