"""What a session keeps for the next window."""

from candide.agents.conversation import Conversation
from candide.agents.events import (
    Answered,
    ApprovalAsk,
    Commands,
    Diff,
    MessageChunk,
    Notice,
    PermissionAsk,
    Prompted,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
    Usage,
)
from candide.ui.agents_window import SessionView

_DIFF = Diff("a.txt", "one", "two")
_TALK = [
    Prompted("hello"),
    ThoughtChunk("I "),
    ThoughtChunk("think"),
    MessageChunk("he"),
    MessageChunk("llo"),
    ToolCall("t1", "Edit", "edit", "pending", (), ()),
    MessageChunk("mean"),
    MessageChunk("while"),
    ToolCall("t1", "Edit a.txt", "edit", "completed", ("a.txt",), (_DIFF,)),
    MessageChunk("done"),
    PermissionAsk(1, "Run", (("a", "Allow once", "allow_once"),), False),
    Answered("permission-1", "chose Allow once"),
    ApprovalAsk(1, "demo.delete", {"path": "a"}),
    Answered("approval-1", "denied"),
    Notice("Installing", key="install"),
    Notice("installed", key="install"),
    TurnEnded("cancelled"),
]


def _view(events):
    view = SessionView(1, "Fake", "folder", "")
    for event in events:
        view.apply(event)
    return view


def _kept(events):
    talk = Conversation()
    for event in events:
        talk.add(event)
    return talk.events()


def test_told_again_the_chat_is_the_same_at_any_moment():
    for count in range(len(_TALK) + 1):
        live, again = _view(_TALK[:count]), _view(_kept(_TALK[:count]))
        assert again.transcript.markdown() == live.transcript.markdown()
        assert (again.pending, again.busy, again.diffs, again.changed) == (
            live.pending, live.busy, live.diffs, live.changed,
        )


def test_pieces_of_a_message_come_joined_and_only_the_last_state_is_kept():
    kept = _kept([Usage(1, 10, None, ""), MessageChunk("a"), Usage(2, 10, None, ""), MessageChunk("b"), Commands(())])
    assert kept == [MessageChunk("ab"), Usage(2, 10, None, ""), Commands(())]


def test_the_diffs_of_a_tool_call_are_kept_once():
    calls = [ToolCall("t1", "Edit", "edit", status, (), (_DIFF,)) for status in ("pending", "running", "completed")]
    assert [call.diffs for call in _kept(calls)] == [(), (), (_DIFF,)]


def test_a_last_state_without_diffs_loses_none():
    calls = [ToolCall("t1", "Edit", "edit", "running", (), (_DIFF,)), ToolCall("t1", "Edit", "edit", "completed", (), ())]
    assert _view(_kept(calls)).changed == {"a.txt"}
