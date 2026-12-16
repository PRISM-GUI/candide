import pytest

from candide.agents.events import (
    Diff,
    MessageChunk,
    Notice,
    PermissionAsk,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
)
from candide.ui.agent_transcript import Card, Transcript


def test_chunks_join_into_one_agent_paragraph():
    transcript = Transcript()

    transcript.add(MessageChunk("hello "))
    transcript.add(MessageChunk("world"))

    markdown = transcript.markdown()
    assert "hello world" in markdown
    assert markdown.count("**agent:**") == 1


def test_user_prompts_and_replies_appear_in_order():
    transcript = Transcript()

    transcript.add_user("first question")
    transcript.add(MessageChunk("first reply"))
    transcript.add_user("second question")
    transcript.add(MessageChunk("second reply"))

    markdown = transcript.markdown()
    assert "**you:** first question" in markdown
    positions = [
        markdown.index(text)
        for text in ("first question", "first reply", "second question", "second reply")
    ]
    assert positions == sorted(positions)


def test_tool_call_update_replaces_its_card_by_id():
    transcript = Transcript()
    diff = Diff("a.txt", "x", "y")
    transcript.add(ToolCall("call-1", "Edit a.txt", "edit", "pending", ("a.txt",), (diff,)))
    transcript.add(
        ToolCall("call-1", "Edit a.txt", "edit", "completed", ("a.txt",), (diff,))
    )
    transcript.add(ToolCall("call-2", "List files", "read", "completed", (), ()))

    cards = transcript.cards()
    assert len(cards) == 2
    assert cards[0] == Card("call-1", "▸ edit Edit a.txt completed", ("diff",))
    assert cards[1].key == "call-2"
    assert cards[1].line == "▸ read List files completed"
    assert cards[1].actions == ()


def test_permission_ask_offers_option_names():
    transcript = Transcript()
    transcript.add(
        PermissionAsk(
            1,
            "Edit a.txt",
            (("allow", "Allow once", "allow_once"), ("reject", "Reject once", "reject_once")),
            False,
            None,
        )
    )

    card = transcript.cards()[-1]
    assert "Edit a.txt" in card.line
    assert card.actions == ("Allow once", "Reject once")


def test_auto_permission_ask_shows_chosen_option_and_has_no_actions():
    transcript = Transcript()
    transcript.add(
        PermissionAsk(
            2,
            "Run command",
            (("allow", "Allow once", "allow_once"), ("reject", "Deny", "reject_once")),
            True,
            "allow",
        )
    )

    card = transcript.cards()[-1]
    assert card.actions == ()
    assert "auto" in card.line
    assert "allow" in card.line and "Allow once" in card.line


def test_ask_answered_later_by_auto_replaces_the_card_by_key():
    transcript = Transcript()
    options = (("allow", "Allow once", "allow_once"),)
    transcript.add(PermissionAsk(7, "Edit", options, False, None))
    transcript.add(PermissionAsk(7, "Edit", options, True, "allow"))

    cards = transcript.cards()
    assert len(cards) == 1
    assert cards[0].actions == ()
    assert "auto" in cards[0].line


def test_notice_and_session_ended_are_cards():
    transcript = Transcript()
    transcript.add(Notice("auto-approved demo.delete"))
    transcript.add(SessionEnded("Agent exited (code 1)"))

    cards = transcript.cards()
    assert len(cards) == 2
    assert "auto-approved demo.delete" in cards[0].line
    assert cards[0].actions == ()
    assert "Agent exited (code 1)" in cards[-1].line
    assert cards[-1].actions == ()


@pytest.mark.parametrize("reason", ["error", "cancelled"])
def test_turn_ended_error_or_cancelled_is_shown(reason):
    transcript = Transcript()
    transcript.add(TurnEnded(reason))

    assert reason in transcript.markdown()


def test_a_normal_turn_end_adds_no_text():
    transcript = Transcript()
    transcript.add(TurnEnded("end_turn"))

    assert "end_turn" not in transcript.markdown()


def test_thoughts_are_in_a_collapsed_quote():
    transcript = Transcript()
    transcript.add(ThoughtChunk("thinking hard"))
    transcript.add(MessageChunk("the answer"))

    markdown = transcript.markdown()
    assert "<details>" in markdown
    assert "> thinking hard" in markdown
    assert "the answer" in markdown


def test_add_approval_and_resolve_by_key():
    transcript = Transcript()

    card = transcript.add_approval("approval-1", "demo.delete", {"path": "a.py"})

    assert card == Card(
        "approval-1", card.line, ("Allow", "Deny")
    )
    assert "demo.delete" in card.line and "a.py" in card.line
    assert transcript.cards() == [card]

    transcript.resolve("approval-1", "Allowed")

    cards = transcript.cards()
    assert len(cards) == 1
    assert cards[0].key == "approval-1"
    assert cards[0].actions == ()
    assert "Allowed" in cards[0].line
