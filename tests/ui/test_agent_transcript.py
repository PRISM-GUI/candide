import pytest

from candide.agents.events import (
    Answered,
    ApprovalAsk,
    Diff,
    MessageChunk,
    Notice,
    PermissionAsk,
    Prompted,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
)
from candide.core.formula_pictures import address_of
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

    transcript.add(Prompted("first question"))
    transcript.add(MessageChunk("first reply"))
    transcript.add(Prompted("second question"))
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
    assert cards[0] == Card("call-1", "Edit a.txt — completed", ("diff",))
    assert cards[1].key == "call-2"
    assert cards[1].line == "List files — completed"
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


def test_a_notice_with_a_key_replaces_the_earlier_one():
    transcript = Transcript()
    transcript.add(Notice("Installing Fake's adapter…", key="install"))
    transcript.add(Notice("Fake's adapter installed", key="install"))

    cards = transcript.cards()
    assert [card.line for card in cards] == ["Fake's adapter installed"]


@pytest.mark.parametrize("reason", ["error", "cancelled"])
def test_turn_ended_error_or_cancelled_is_shown(reason):
    transcript = Transcript()
    transcript.add(TurnEnded(reason))

    assert reason in transcript.markdown()


def test_a_normal_turn_end_adds_no_text():
    transcript = Transcript()
    transcript.add(TurnEnded("end_turn"))

    assert "end_turn" not in transcript.markdown()


def test_a_thought_is_one_line_until_it_is_opened():
    transcript = Transcript()
    transcript.add(ThoughtChunk("first idea"))
    transcript.add(MessageChunk("the answer"))
    transcript.add(ThoughtChunk("second"))
    assert transcript.markdown() == "\n\n".join(
        ["[▸ thinking](<thinking:0>)", "**agent:** the answer", "[▸ thinking](<thinking:1>)"]
    )

    transcript.toggle_thought(1)
    transcript.add(ThoughtChunk(" idea\non two lines"))
    transcript.add(MessageChunk("done"))
    markdown = transcript.markdown()
    assert "[▾ thinking](<thinking:1>)\n\n> second idea\n> on two lines\n\n**agent:** done" in markdown
    assert "first idea" not in markdown

    transcript.toggle_thought(1)
    assert "second idea" not in transcript.markdown()


def test_add_approval_and_resolve_by_key():
    transcript = Transcript()

    transcript.add(ApprovalAsk(1, "demo.delete", {"path": "a.py"}))
    (card,) = transcript.cards()

    assert card == Card(
        "approval-1", card.line, ("Allow", "Deny")
    )
    assert "demo.delete" in card.line and "a.py" in card.line
    assert transcript.cards() == [card]

    transcript.add(Answered("approval-1", "Allowed"))

    cards = transcript.cards()
    assert len(cards) == 1
    assert cards[0].key == "approval-1"
    assert cards[0].actions == ()
    assert "Allowed" in cards[0].line


def test_tool_calls_sit_in_the_chat_between_the_messages_around_them():
    transcript = Transcript()
    transcript.add(MessageChunk("before"))
    transcript.add(ToolCall("call-1", "List files", "read", "completed", (), ()))
    transcript.add(MessageChunk("after"))

    markdown = transcript.markdown()
    positions = [markdown.index(text) for text in ("before", "List files — completed", "after")]
    assert positions == sorted(positions)


def test_a_tool_call_update_changes_its_chat_line_in_place():
    transcript = Transcript()
    transcript.add(ToolCall("call-1", "List files", "read", "pending", (), ()))
    transcript.add(MessageChunk("meanwhile"))
    transcript.add(ToolCall("call-1", "List files", "read", "completed", (), ()))

    markdown = transcript.markdown()
    assert "List files — pending" not in markdown
    assert markdown.index("List files — completed") < markdown.index("meanwhile")


def test_tool_calls_in_a_row_form_one_list():
    transcript = Transcript()
    transcript.add(ToolCall("call-1", "List files", "read", "completed", (), ()))
    transcript.add(ToolCall("call-2", "Read a.py", "read", "completed", (), ()))

    assert "- List files — completed\n- Read a\\.py — completed" in transcript.markdown()


def test_a_tool_title_cannot_add_markup_to_the_chat():
    transcript = Transcript()
    title = "grep -nE '^(class|def)' *.py [x](diff:call-9) <b>"
    transcript.add(ToolCall("call-1", title, "execute", "completed", (), ()))

    line = next(line for line in transcript.markdown().splitlines() if "grep" in line)
    assert "\\[x\\]\\(diff\\:call\\-9\\)" in line
    assert "\\*\\.py" in line and "\\<b\\>" in line and "\\|" in line


def test_a_tool_call_with_diffs_links_to_its_diff():
    transcript = Transcript()
    diff = Diff("a.txt", "x", "y")
    transcript.add(ToolCall("call-1", "Edit a.txt", "edit", "completed", ("a.txt",), (diff,)))

    assert "[Δ diff](<diff:call-1>)" in transcript.markdown()


@pytest.mark.parametrize("text", ["```\ncode\n```", "# Title", "- item", "1. one", "| a |\n|---|", "> quote", "<b>x</b>"])
def test_an_answer_that_begins_with_a_block_keeps_it(text):
    transcript = Transcript()
    transcript.add(MessageChunk(text))
    assert transcript.markdown() == f"**agent:**\n\n{text}"


def test_a_formula_of_an_answer_is_a_picture_and_two_answers_make_none_together():
    transcript = Transcript()
    transcript.add(MessageChunk("$$\nx^2\n$$"))
    transcript.add(TurnEnded("end_turn"))
    transcript.add(MessageChunk("costs $$ a\n\nand $$ b"))
    assert transcript.markdown().startswith(f"**agent:**\n\n![x²]({address_of('x^2')})")
    assert transcript.markdown().endswith("costs $$ a\n\nand $$ b")
