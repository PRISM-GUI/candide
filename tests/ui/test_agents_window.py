"""The Agents panel's per-session state, without a window."""

import logging

from candide.agents.events import PermissionAsk, SessionEnded, TurnEnded
from candide.ui.agents_window import SessionView


def _view():
    return SessionView(1, "Fake", "folder", "")


def _ask(ask_id=1, options=(("allow", "Allow once", "allow_once"), ("reject", "Reject once", "reject_once"))):
    return PermissionAsk(ask_id, "Edit a.txt", tuple(options), False, None)


def _lines(view):
    return [card.line for card in view.transcript.cards()]


def test_a_turn_ending_drops_pending_permission_asks_and_marks_their_cards():
    view = _view()
    view.apply(_ask())
    view.add_approval("demo.delete", {}, lambda allowed: None)
    view.apply(TurnEnded("cancelled"))

    assert [item.kind for item in view.pending] == ["approval"]
    assert _lines(view)[0].endswith("cancelled")


def test_a_session_ending_drops_everything_pending_and_marks_the_cards():
    view = _view()
    view.apply(_ask())
    view.add_approval("demo.delete", {}, lambda allowed: None)
    view.apply(SessionEnded("bye"))

    assert view.pending == []
    assert _lines(view)[0].endswith("session ended")
    assert _lines(view)[1].endswith("session ended")


def test_more_options_than_buttons_are_logged(caplog):
    options = tuple((str(i), f"Option {i}", "allow_once") for i in range(5))
    with caplog.at_level(logging.WARNING):
        _view().apply(_ask(options=options))

    assert "5 options" in caplog.text
