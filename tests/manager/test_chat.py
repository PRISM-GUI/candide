"""What the manager's chat keeps of the projects' conversations."""

import pytest

from candide.agents.events import (
    MessageChunk, Notice, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded, UserMessage,
)
from candide.manager.news import said_by_user
from candide.manager.chat import Chat, Said, Turns, report, unseen


def _told(*events):
    turns = Turns()
    return [said for event in events for said in turns.add(event)]


def _tool(id="t", status="completed"):
    return ToolCall(id, "Edit", "edit", status, (), ())


def test_each_turn_keeps_its_number_and_its_report(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.manager.chat._KEPT", 4)
    chat = Chat(tmp_path / "chat.json")
    for number in range(1, 5):
        chat.add(Said("a", "you", f"ask {number}"), Said("b", "you", "other"))
        chat.add(Said("a", "agent", f"report {number}"))
    chat.add(Said("a", "waiting", "later", "m1"), Said("a", "you", "ask 5"))
    again = Chat(tmp_path / "chat.json").of("a")
    last = report(again)
    assert (last.turn, last.said, last.newest, last.oldest) == (4, "report 4", 5, 4)
    assert report(again, 5).said == "" and report(chat.of("b")).newest == 4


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


def _words(text):
    """"a" is said by the user, "A" by the agent, "!" is a failure."""
    return [("failed", "!") if each == "!" else ("agent" if each.isupper() else "you", each) for each in text]


@pytest.mark.parametrize(("saved", "past", "new"), [
    ("aAbB", "aAbB", ""), ("aAb", "aAbBcC", "BcC"), ("bB", "aAbBc", "c"), ("zZaAb", "aAbB", "B"),
    ("aAaA", "aAaA", ""), ("", "aA", ""), ("x", "aA", ""), ("aA", "", ""),
    ("a!b", "abB", "B"), ("aA!b", "abB", "B"), ("a!", "a!", ""), ("a", "a!", "!"), ("aA", "aX", ""),
])
def test_what_was_said_meanwhile_is_added_once(saved, past, new):
    """The user's words say where the two meet: failures are not replayed, answers may be told otherwise."""
    assert unseen(_words(saved), _words(past)) == _words(new)


def test_a_first_message_answered_meanwhile_is_found_by_its_text():
    assert unseen([], _words("aAbB"), sent=["b"]) == _words("bB")


def test_a_busy_project_does_not_push_out_a_quiet_one(tmp_path):
    chat = Chat(tmp_path / "chat.json")
    chat.add(Said("/quiet", "you", "a"))
    chat.add(*(Said("/busy", "you", str(number)) for number in range(1000)))
    assert len(chat.of("/quiet")) == 1 and len(chat.of("/busy")) == 200 and chat.of("/busy")[-1].text == "999"


def test_a_message_changes_state_in_its_place(tmp_path):
    chat = Chat(tmp_path / "chat.json")
    chat.add(Said("/p", "waiting", "a", "1"), Said("/p", "you", "b"))
    chat.replace("1", Said("/p", "unsent", "a", "1", "gone"))
    assert [said.kind for said in Chat(chat.file).entries()] == ["unsent", "you"]
    chat.replace("1", None)
    assert [said.text for said in chat.entries()] == ["b"]


def test_the_files_come_back(tmp_path):
    chat = Chat(tmp_path / "state" / "chat.json")
    for number in range(600):
        chat.add(Said("/p" if number % 2 else "/q", "you", str(number)))
    again = Chat(chat.file)
    assert again.entries() == chat.entries() and len(again.entries()) == 400 and again.entries()[-1].text == "599"
    assert {said.project for said in again.of("/p")} == {"/p"}


def test_a_broken_file_is_an_empty_chat(tmp_path):
    (tmp_path / "chat.json").write_text('[{"project": 1}]')
    assert Chat(tmp_path / "chat.json").entries() == []


def test_what_candide_added_to_a_prompt_is_not_the_users():
    from candide.manager.news import News

    news, turns = News(), Turns(said_by_user)
    news.ended("prism", "ok")
    assert turns.add(Prompted(news.take("go"))) == [("you", "go")]
    turns.add(MessageChunk("fine"))
    news.ended("prism", "ok")
    assert turns.add(Prompted(news.wake())) == [("agent", "fine")]
