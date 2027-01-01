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
from candide.manager.news import FROM_CANDIDE
from candide.ui.agent_transcript import Card, ChatTones, Transcript

PLAIN = ChatTones("", "", "")  # no tone: a bubble on no background, a thought in the bar of a quote


def test_chunks_join_into_one_agent_paragraph():
    transcript = Transcript()

    transcript.add(MessageChunk("hello "))
    transcript.add(MessageChunk("world"))

    markdown = transcript.markdown()
    assert markdown == "**Agent**\n\nhello world"


def test_user_prompts_and_replies_appear_in_order():
    transcript = Transcript()

    transcript.add(Prompted("first question"))
    transcript.add(MessageChunk("first reply"))
    transcript.add(Prompted("second question"))
    transcript.add(MessageChunk("second reply"))

    markdown = transcript.markdown(PLAIN)
    assert markdown.startswith('<div data-bubble="right">\n\nfirst question\n\n</div>')
    assert markdown.count('<div data-bubble="right">') == 2  # one bubble for each prompt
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


def test_a_permission_ask_is_the_line_of_the_call_it_is_for():
    """One line for a call, which says what it does now: pending, then the question, then what came of it."""
    transcript = Transcript()
    diff = Diff("a.txt", "one", "two")
    options = (("allow", "Allow once", "allow_once"), ("reject", "Reject once", "reject_once"))
    transcript.add(ToolCall("call-1", "Edit a.txt", "edit", "pending", ("a.txt",), (diff,)))
    transcript.add(PermissionAsk(7, "Edit a.txt", options, False, None, tool="call-1"))

    (card,) = transcript.cards()
    assert card.key == "call-1" and card.line == "Edit a.txt"
    assert card.actions == ("Allow once", "Reject once")

    transcript.add(Answered("permission-7", "chose Allow once"))
    (card,) = transcript.cards()
    assert card.line == "Edit a.txt \u2014 chose Allow once" and card.actions == ()

    transcript.add(ToolCall("call-1", "Edit a.txt", "edit", "completed", ("a.txt",), (diff,)))
    assert transcript.cards() == [Card("call-1", "Edit a.txt \u2014 completed", ("diff",))]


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
        ["[*▸ Thinking*](<thinking:0>)", "**Agent**", "the answer", "[*▸ Thinking*](<thinking:1>)"]
    )

    transcript.toggle_thought(1)
    transcript.add(ThoughtChunk(" idea\non two lines"))
    transcript.add(MessageChunk("done"))
    markdown = transcript.markdown(PLAIN)
    assert "[*▾ Thinking*](<thinking:1>)\n\n> *second idea*\n> *on two lines*\n\ndone" in markdown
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


def test_tool_calls_in_a_row_are_lines_of_one_paragraph():
    transcript = Transcript()
    transcript.add(ToolCall("call-1", "List files", "read", "completed", (), ()))
    transcript.add(ToolCall("call-2", "Read a.py", "read", "completed", (), ()))

    assert "*⚙ List files — completed*  \n*⚙ Read a\\.py — completed*" in transcript.markdown()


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
    assert transcript.markdown() == f"**Agent**\n\n{text}"


def test_a_formula_of_an_answer_is_a_picture_and_two_answers_make_none_together():
    transcript = Transcript()
    transcript.add(MessageChunk("$$\nx^2\n$$"))
    transcript.add(TurnEnded("end_turn"))
    transcript.add(MessageChunk("costs $$ a\n\nand $$ b"))
    assert transcript.markdown().startswith(f"**Agent**\n\n![x²]({address_of('x^2')})")
    assert transcript.markdown().endswith("costs $$ a\n\nand $$ b")


def test_the_agent_is_named_once_a_turn_above_its_first_words():
    transcript = Transcript("Claude Code")
    transcript.add(Prompted("go"))
    transcript.add(MessageChunk("looking"))
    transcript.add(ToolCall("call-1", "Read a.py", "read", "completed", (), ()))
    transcript.add(MessageChunk("- one\n- two"))
    transcript.add(Prompted("again"))
    transcript.add(MessageChunk("yes"))

    assert transcript.markdown(PLAIN) == "\n\n".join([
        '<div data-bubble="right">', "go", "</div>", "**Claude Code**", "looking", "*⚙ Read a\\.py — completed*", "- one\n- two",
        '<div data-bubble="right">', "again", "</div>", "**Claude Code**", "yes",
    ])


def test_a_prompt_keeps_its_lines_and_a_message_of_candide_is_named_so():
    transcript = Transcript()
    transcript.add(Prompted("first\n\nthird"))
    assert transcript.markdown(PLAIN) == '<div data-bubble="right">\n\nfirst  \n  \nthird\n\n</div>'
    transcript = Transcript()
    transcript.add(Prompted(f"{FROM_CANDIDE} a build failed"))
    assert transcript.markdown(PLAIN).startswith('<div data-bubble="right">\n\n**Candide**')


def test_a_prompt_is_a_bubble_on_its_tone_and_what_was_thought_on_another():
    transcript = Transcript()
    transcript.add(Prompted("why?"))
    transcript.add(ThoughtChunk("the linker\n\nthe ABI"))
    transcript.add(MessageChunk("because"))
    transcript.add(Prompted(f"{FROM_CANDIDE} a build failed"))
    transcript.toggle_thought(0)
    assert transcript.markdown(ChatTones("info", "warning", "muted")) == "\n\n".join([
        '<div data-tone="info" data-bubble="right">', "why?", "</div>",
        "[*▾ Thinking*](<thinking:0>)", '<div data-tone="muted">', "*the linker*  \n\n*the ABI*  ", "</div>",
        "**Agent**", "because",
        '<div data-tone="warning" data-bubble="right">', "**Candide**", f"{FROM_CANDIDE} a build failed", "</div>",
    ])


def test_prompts_in_a_row_are_bubbles_of_their_own():
    transcript = Transcript()
    transcript.add(Prompted("one"))
    transcript.add(Prompted("two"))
    transcript.add(MessageChunk("yes"))
    transcript.add(Prompted("three"))
    assert transcript.markdown(PLAIN) == "\n\n".join([
        '<div data-bubble="right">', "one", "</div>", '<div data-bubble="right">', "two", "</div>",
        "**Agent**", "yes", '<div data-bubble="right">', "three", "</div>",
    ])


def test_an_agent_name_cannot_add_markup():
    transcript = Transcript("*bold* [x](y)")
    transcript.add(MessageChunk("hi"))
    assert transcript.markdown().startswith("**\\*bold\\* \\[x\\]\\(y\\)**")


def _shell(output, call="call-1", command='grep -E "a|b" *.py > out.txt', description="Find the files"):
    return ToolCall(call, command, "execute", "completed", (), (), command, description, output)


def test_a_shell_command_is_a_block_of_its_own_under_what_it_is_for():
    transcript = Transcript()
    transcript.add(ToolCall("call-0", "Read a.py", "read", "completed", (), ()))
    transcript.add(_shell("a.py\nb.py"))
    transcript.add(ToolCall("call-2", "Read b.py", "read", "completed", (), ()))

    assert transcript.markdown() == "\n\n".join([
        "*⚙ Read a\\.py — completed*",
        "*⚙ Find the files — completed*",
        '```bash\ngrep -E "a|b" *.py > out.txt\n```',
        "*Output*",
        '<div data-tone="muted">', "```console\na.py\nb.py\n```", "</div>",  # apart from the command, on a tone
        "*⚙ Read b\\.py — completed*",
    ])


def test_a_long_output_is_folded_until_it_is_opened():
    transcript = Transcript()
    transcript.add(_shell("\n".join(map(str, range(40))), description=""))

    folded = transcript.markdown()
    assert "*⚙ Shell command — completed*" in folded
    assert folded.endswith("[*▸ Output · 40 lines*](<output:call-1>)") and "39" not in folded
    transcript.toggle_output("call-1")
    assert transcript.markdown().endswith("[*▾ Output · 40 lines*](<output:call-1>)\n\n<div data-tone=\"muted\">\n\n```console\n" + "\n".join(map(str, range(40))) + "\n```\n\n</div>")


def test_backticks_in_a_command_cannot_end_its_block():
    transcript = Transcript()
    transcript.add(_shell("", command="echo ```` `date`"))

    assert "`````bash\necho ```` `date`\n`````" in transcript.markdown()


def test_a_description_cannot_add_markup():
    transcript = Transcript()
    transcript.add(_shell("", description="[x](diff:call-9) *bold*"))

    assert "*⚙ \\[x\\]\\(diff\\:call\\-9\\) \\*bold\\* — completed*" in transcript.markdown()


BUBBLES = ChatTones("info", "warning", "muted")


def test_a_prompt_is_a_bubble_on_the_right_its_time_in_its_corner():
    transcript = Transcript()
    transcript.add(Prompted("why?", at="14:02"))
    transcript.add(Prompted("and how?\nsay", at="14:03"))
    transcript.add(MessageChunk("because"))
    transcript.add(Prompted(f"{FROM_CANDIDE} a build failed", at="14:05"))
    assert transcript.markdown(BUBBLES) == "\n\n".join([
        '<div data-tone="info" data-bubble="right" data-time="14:02">', "why?", "</div>",
        '<div data-tone="info" data-bubble="right" data-time="14:03">', "and how?  \nsay", "</div>",
        "**Agent**", "because",
        '<div data-tone="warning" data-bubble="right" data-time="14:05">', "**Candide**", f"{FROM_CANDIDE} a build failed", "</div>",
    ])


def test_a_bubble_keeps_its_code_and_cannot_be_ended_by_it():
    transcript = Transcript()
    transcript.add(Prompted("so:\n```\n</div>\n```"))
    markdown = transcript.markdown(BUBBLES)
    assert markdown.startswith('<div data-tone="info" data-bubble="right">') and "*" not in markdown
    assert "```  \n</div>  \n```" in markdown and markdown.endswith("\n\n</div>")


def test_a_bubble_with_no_tone_and_a_time_that_is_no_time():
    transcript = Transcript()
    transcript.add(Prompted("hi", at='1" onclick="x'))
    assert transcript.markdown(ChatTones("", "", "")) == '<div data-bubble="right">\n\nhi\n\n</div>'


@pytest.mark.parametrize("written, kept", [
    ("a ` then </div>", "a ` then \\</div>"),
    ("`` a ` </b> `` </div>", "`` a ` </b> `` \\</div>"),
    ("kept already \\</div>", "kept already \\</div>"),
    ("a backslash \\\\</div>", "a backslash \\\\\\</div>"),
    ("```not a block``` </div>\n</div>", "```not a block``` \\</div>  \n\\</div>"),
    ("````\n```\n</div>\n````\n</div>", "````  \n```  \n</div>  \n````  \n\\</div>"),
    ("```\nleft open", "```  \nleft open\n```"),
])
def test_whatever_a_prompt_holds_its_box_ends_after_it(written, kept):
    transcript = Transcript()
    transcript.add(Prompted(written))
    assert transcript.markdown(ChatTones()).endswith(f"{kept}\n\n</div>")


def test_a_status_cannot_add_markup():
    transcript = Transcript()
    transcript.add(ToolCall("call-1", "make", "execute", "*done* </div>", (), (), "make", "Build", ""))
    assert "\\*done\\* \\<\\/div\\>" in transcript.markdown()
