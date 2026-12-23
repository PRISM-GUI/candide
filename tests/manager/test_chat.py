"""What the manager's chat keeps of the projects' conversations."""

import pytest

from candide.agents.events import (
    MessageChunk, Notice, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded, UserMessage,
)
from candide.manager.chat import Chat, Said, Turns, unseen


def _told(*events):
    turns = Turns()
    return [said for event in events for said in turns.add(event)]


def _tool(id="t", status="completed"):
    return ToolCall(id, "Edit", "edit", status, (), ())


def test_only_the_final_answer_is_told():
    assert _told(
        Prompted("go"), MessageChunk("I look"), _tool(), ThoughtChunk("hm"), MessageChunk("Done, "),
        _tool(), MessageChunk("all good"), Notice("n"), TurnEnded("end_turn"),
    ) == [("you", "go"), ("agent", "Done, all good")]


def test_a_turn_that_ends_with_a_tool_tells_its_last_words():
    assert _told(Prompted("go"), MessageChunk("I fix it"), _tool(), TurnEnded("end_turn")) == [
        ("you", "go"), ("agent", "I fix it")]


def test_a_failed_turn_says_why():
    assert _told(Prompted("go"), TurnEnded("error")) == [("you", "go"), ("failed", "its turn ended with an error")]
    assert _told(Prompted("go"), MessageChunk("half"), TurnEnded("cancelled")) == [
        ("you", "go"), ("agent", "half"), ("failed", "stopped")]
    assert _told(SessionEnded("the agent is gone")) == [("failed", "the agent is gone")]


def test_a_conversation_taken_up_has_no_ends_of_turn():
    assert _told(UserMessage("a"), MessageChunk("b"), UserMessage("c"), MessageChunk("d"), Prompted("e")) == [
        ("you", "a"), ("agent", "b"), ("you", "c"), ("agent", "d"), ("you", "e")]


def test_a_very_long_answer_is_cut():
    (_you, (_kind, text)) = _told(Prompted("go"), MessageChunk("x" * 100_000), TurnEnded("end_turn"))
    assert len(text) < 30_000 and text.endswith("…")


@pytest.mark.parametrize(("saved", "past", "new"), [
    ("abc", "abc", ""), ("abc", "abcde", "de"), ("bc", "abcd", "d"), ("zabc", "abcd", "d"),
    ("abab", "abab", ""), ("", "abc", ""), ("xyz", "abc", ""), ("abc", "", ""),
])
def test_what_was_said_meanwhile_is_added_once(saved, past, new):
    assert "".join(unseen(list(saved), list(past))) == new


def test_the_files_come_back(tmp_path):
    chat = Chat(tmp_path / "state" / "chat.json")
    for number in range(600):
        chat.add(Said("/p" if number % 2 else "/q", "you", str(number)))
    again = Chat(chat.file)
    assert again.entries() == chat.entries() and len(again.entries()) == 500 and again.entries()[-1].text == "599"
    assert {said.project for said in again.of("/p")} == {"/p"}


def test_a_broken_file_is_an_empty_chat(tmp_path):
    (tmp_path / "chat.json").write_text('[{"project": 1}]')
    assert Chat(tmp_path / "chat.json").entries() == []
