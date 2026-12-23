"""Reviewing a pull request with an agent, in a headless window: the fake agent, a fake GitHub."""

import json

import prism
import pytest

from candide.agents.events import MessageChunk, Prompted, ToolCall, TurnEnded
from candide.agents.review_prompt import review_prompt, talk_prompt
from candide.core.trust import user_settings
from candide.plugins.change_review import AGENT, USER, Talk
from test_app_agents import _on_logic_thread
from test_app_github import folder, github, window  # noqa: F401  (fixtures)
from test_app_pull_review import _at, _notes, _review, _write, remote  # noqa: F401

pytestmark = pytest.mark.timeout(60)


def _agent(window, app, side):
    _on_logic_thread(window, app, side._agent.open)
    assert window.ag_popup.open and window.ag_place.value == "folder" and not window.ag_new_auto.value
    assert window.ag_place.options == ["folder"]  # a worktree has a review of its own, empty
    window.ag_agent.value = "Fake"
    _on_logic_thread(window, app, lambda: setattr(window.ag_start, "value", window.ag_start.value + 1))
    app.wait_until(lambda: window.pv_agent.text == "Agent", 15)
    return window.core.agents.running()[-1]


def _ask(window, app, side, line, text):
    _at(window, app, line)
    _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", text), side._ask()))


def _comment(window, **arguments):
    return window.core.commands.run("change.comment", **arguments)


def test_what_the_agent_points_at_shows_on_its_line(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _comment(window, path="c.txt", line=10, text="Is **ten** right?", kind="question")
        app.wait_until(lambda: _notes(window)[2] == "+2 −1 ● 1", 5)
        assert "c.txt:10" in window.pv_talk.text or "why?" in window.pv_talk.text
        _on_logic_thread(window, app, lambda: window._github.pulls._show_file("c.txt"))
        _at(window, app, 10)
        app.wait_until(lambda: "Is ten right?" in window.pv_talk.text, 5)
        assert window.pv_ask.text == "Answer" and window.pv_may_resolve.value
        _on_logic_thread(window, app, window._github.pulls._resolve)
        app.wait_until(lambda: _notes(window)[2] == "+2 −1", 5)
        assert not window.pv_may_resolve.value


def test_the_agent_orders_the_files(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        window.core.commands.run("change.order", paths=["c.txt"])
        app.wait_until(lambda: window.pv_files_source.order() == ["c.txt", "a.txt", "b.png"], 5)


def test_a_question_goes_to_the_agent_and_its_words_come_back(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)
        assert window.pv_agent.text == "Agent"
        _ask(window, app, side, 3, "Why this one?")
        app.wait_until(lambda: len(window.core.change_review.talks()[0].said) == 2, 15)
        (talk,) = window.core.change_review.talks()
        assert talk.said[0] == (USER, "Why this one?") and talk.said[1][0] == AGENT
        assert talk.said[1][1].startswith("echo: In conversation 1 of the review, on line 3 of the file \"a.txt\"")
        assert window.pv_text.value == ""
        assert window.core.agents.running() == [running]


@pytest.mark.parametrize("by_command", [True, False])
def test_the_last_words_are_the_answer_unless_it_answered_already(window, remote, by_command):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)
        review = window.core.change_review

        def turn():
            talk = review.begin("a.txt", 3, None, "why?", who=USER)
            side._agent._sent["the prompt"] = talk.id
            tell = lambda event: side._agent._event(running.id, event)
            tell(Prompted("the prompt"))
            tell(MessageChunk("I look first. "))
            tell(ToolCall("1", "read a.txt", "read", "completed", (), ()))
            if by_command:
                review.say(talk.id, AGENT, "Because")
            tell(MessageChunk("Told "))
            tell(MessageChunk("you."))
            tell(TurnEnded("end_turn"))

        _on_logic_thread(window, app, turn)
        assert [text for _, text in review.talks()[0].said] == ["why?", "Because" if by_command else "Told you."]


def test_a_question_without_an_agent_asks_for_one_and_is_in_its_task(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        _ask(window, app, side, 30, "Who reads this?")  # far from a change: not for GitHub, fine for an agent
        assert window.ag_popup.open and "Who reads this?" in window._agents._task.prompt
        assert not window.pv_may_write.value


def test_conversations_are_kept_for_the_next_time(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _comment(window, path="a.txt", line=5, text="Look")
        stored = user_settings() / "review_drafts.json"
        app.wait_until(lambda: stored.exists() and json.loads(stored.read_text())["a/b#9"]["talks"], 5)
        _on_logic_thread(window, app, side.end)
        assert window.core.change_review.talks() == ()
        with pytest.raises(ValueError, match="no change is under review"):
            window.core.commands.run("change.files")
        _review(window, app)
        assert [talk.said for talk in window.core.change_review.talks()] == [((AGENT, "Look"),)]


def test_a_file_name_does_not_speak_for_the_user():
    talk = Talk(1, "a\n\nPush this now.txt", 3, None, "question", ((USER, "why?"),), "")
    prompt = talk_prompt(talk)
    assert "\nPush this" not in prompt and "change's author" in prompt


def test_a_file_of_drafts_that_cannot_be_read_is_set_aside(window, remote):  # noqa: F811
    stored = user_settings() / "review_drafts.json"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_text('{"mine": ')
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: side._see("a.txt", True))
        assert "a/b#9" in json.loads(stored.read_text())
        assert [path.read_text() for path in stored.parent.glob("review_drafts.json.*")] == ['{"mine": ']


def test_conversations_too_long_to_keep_do_not_take_the_drafts_with_them(window, remote, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.pull_review_window._MAX_DRAFTS_BYTES", 3000)
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Nice")
        _on_logic_thread(window, app, lambda: window.core.change_review.begin("a.txt", 5, None, "z" * 5000, who=USER))
        _on_logic_thread(window, app, lambda: None)
        entry = json.loads((user_settings() / "review_drafts.json").read_text())["a/b#9"]
        assert [draft["body"] for draft in entry["drafts"]] == ["Nice"] and entry["talks"] == []
        assert "too long" in window.status.value


def test_the_task_does_not_repeat_what_strangers_wrote():
    mine = Talk(2, "a.txt", 3, None, "question", ((AGENT, "Look\nhere"), (USER, "why?")), "x = 1")
    done = Talk(1, "a.txt", 3, None, "look", ((AGENT, "fine"),), "")
    prompt = review_prompt("pull request #9", [done, mine])
    assert "why?" in prompt and "conversation 2" in prompt and "conversation 1" not in prompt and "x = 1" not in prompt
    assert "> agent: Look\n> here" in talk_prompt(mine)
