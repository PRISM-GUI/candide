"""The manager's window: its list, chat, questions and prompt, on fake links."""

import dataclasses
import itertools
import re
import time
from concurrent.futures import Future

import prism
import pytest

from candide.agents.events import Diff, MessageChunk, Prompted, ToolCall, TurnEnded, UserMessage
from candide.core.agents import AgentSpec
from candide.core.recent import RecentFolders
from candide.manager.chat import Chat, Said
from candide.manager.link import Picture
from candide.manager.project_list import ProjectList
from candide.ui.manager_window import manager_window

_SPECS = [AgentSpec("claude", "Claude Code", ("claude",)), AgentSpec("vibe", "Vibe", ("vibe",))]


class FakeLink:
    def __init__(self, project, tell):
        self.project, self._tell, self.picture = project, tell, Picture()
        self.asked: list[tuple] = []
        self.run = lambda: None  # what was posted: with no app running, nothing else does

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.asked.append((name, *args))

    def changes(self):
        done = Future()
        done.set_result("--- a/x\n+++ b/x\n-one\n+two\n")
        return done

    def tell(self, what, *more):
        self._tell(self, what, *more)
        self.run()

    def seen(self, **how):
        self.picture = dataclasses.replace(self.picture, **how)
        self.tell("picture")

    def says(self, *events, session=1, past=False):
        for event in events:
            self.tell("event", session, event, past)


def _question(id=1, session=1, title="run `uv sync`", options=(("yes", "Allow", "allow_once"), ("no", "Refuse", "reject_once"))):
    return {"session": session, "kind": "permission", "id": id, "title": title, "options": [list(each) for each in options]}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.manager_window._pause", lambda _took: 0.0)
    made, errors = [], []
    prism.on_error(errors.append)  # an observer's error is only printed otherwise

    class Rig:
        def __init__(self, *names):
            self.links: dict[str, FakeLink] = {}
            self.quits = 0
            self.running = False
            self.dialogs = []
            self.projects = ProjectList(tmp_path / "projects.json")
            self.recent = RecentFolders(tmp_path / "recent.json")
            for name in names:
                (tmp_path / name).mkdir(exist_ok=True)
                self.projects.add(tmp_path / name, "claude")
            self.chat = Chat(tmp_path / "chat.json")
            self.window = manager_window(
                self.projects, self.chat, link=self._link, recent=self.recent, agents=_SPECS,
                choose_files=lambda on_done, **how: self.dialogs.append(on_done), quit=self._quit, settle=0.0,
            )
            made.append(self)

        def _link(self, project, tell):
            self.links[project.name] = FakeLink(project, tell)
            self.links[project.name].run = lambda: None if self.running else self.window._run_posted()
            return self.links[project.name]

        def _quit(self):
            self.quits += 1

        def rows(self):
            rows = self.window.rows_source
            nodes = [rows.root_at(index) for index in range(rows.root_count())]
            return [(rows.label(node), rows.note(node)) for node in nodes]

        def select(self, index):
            self.window.rows.selected = self.window.rows_source.root_at(index)

        def write(self, text):
            self.window.prompt.value = text
            self.window.submit()

        def sent(self, name):
            return [each[1] for each in self.links[name].asked if each[0] == "send"]

        def link(self, words):
            """Clicks the link that says `words`."""
            (target,) = re.findall(rf"\[{re.escape(words)}\]\(<([^>]*)>\)", self.window._text())
            self.window.link_clicked(target)

        def join(self, name, *past, **how):
            """The link found the project, and was told its past."""
            self.links[name].tell("joined")
            self.links[name].says(*past, past=True)
            self.links[name].tell("followed")
            self.links[name].seen(**{"how": "idle", "session": 1, **how})

    yield Rig
    prism.on_error(None)
    for each in made:
        each.window.close()
    assert errors == []


def _shown(rig):
    return rig.window.shown_text.text


def test_the_list_says_how_each_is(rig):
    app = rig("prism", "candide")
    assert app.rows() == [("All projects", ""), ("prism", "not started"), ("candide", "not started")]
    app.links["prism"].seen(how="working", auto=True)
    assert app.rows()[1] == ("prism", "working  auto-approves")
    app.links["candide"].seen(how="asks you", questions=(_question(),))
    assert app.rows()[0] == ("All projects", "1 question") and app.rows()[2] == ("candide", "asks you")


def test_a_message_goes_to_the_one_named(rig):
    app = rig("prism", "candide")
    app.select(1)
    app.write("@Candide, also update the docs")
    assert app.sent("candide") == ["also update the docs"] and app.links["prism"].asked == []
    assert app.window.prompt.value == ""


def test_without_a_name_it_goes_to_the_one_selected(rig):
    app = rig("prism", "candide")
    app.select(2)
    app.write("go on")
    assert app.sent("candide") == ["go on"]


@pytest.mark.parametrize("text", ["go on", "@nobody go on", "@prism", "@prism   "])
def test_with_nobody_or_nothing_to_send_the_text_stays(rig, text):
    app = rig("prism")
    app.write(text)
    assert app.links["prism"].asked == [] and app.window.prompt.value == text and "@" in app.window.status.value


def test_a_message_shows_at_once_then_as_said(rig):
    app = rig("prism")
    app.write("@prism hello")
    assert "hello" in _shown(app) and "being sent" in _shown(app)
    (_name, _text, id), = app.links["prism"].asked
    app.links["prism"].tell("sent", id)
    app.join("prism", how="working", busy=True)
    app.links["prism"].says(Prompted("hello"))
    assert [(said.kind, said.text) for said in app.chat.entries()] == [("you", "hello")]


def test_an_unsent_message_stays_and_goes_again(rig):
    app = rig("prism", "candide")
    app.write("@prism one")
    app.write("@candide two")
    for name in ("prism", "candide"):
        app.links[name].tell("unsent", app.links[name].asked[0][2], "its folder is not trusted")
    assert "not sent: its folder is not trusted" in _shown(app) and app.window.prompt.value == ""
    app.select(1)
    app.link("Send again")
    assert app.sent("prism") == ["one", "one"] and app.sent("candide") == ["two"] and "being sent" in _shown(app)
    app.select(2)
    app.link("Edit")
    assert app.window.prompt.value == "@candide two" and app.chat.of(str(app.links["candide"].project.folder)) == []


def test_edit_does_not_mix_with_what_is_typed(rig):
    app = rig("prism")
    app.write("@prism one")
    app.links["prism"].tell("unsent", app.links["prism"].asked[0][2], "gone")
    app.window.prompt.value = "@prism another"
    app.link("Edit")
    assert app.window.prompt.value == "@prism another" and "first" in app.window.status.value
    app.link("Drop")
    assert app.chat.entries() == []


def test_a_message_waits_for_the_turn_and_is_taken_back(rig):
    app = rig("prism")
    app.join("prism", how="working", busy=True)
    app.write("@prism later")
    app.links["prism"].tell("sent", app.links["prism"].asked[0][2])
    app.links["prism"].seen(waiting=("later",))
    assert "waiting" in _shown(app)
    app.link("Take back")
    assert app.links["prism"].asked[-1] == ("take_back",)
    app.links["prism"].tell("taken", "later")
    app.links["prism"].seen(waiting=())
    assert "taken back" in _shown(app)


def test_a_message_that_waited_when_the_project_died_is_not_sent(rig):
    app = rig("prism")
    app.join("prism", how="working", busy=True)
    app.write("@prism later")
    app.links["prism"].tell("sent", app.links["prism"].asked[0][2])
    app.links["prism"].seen(waiting=("later",))
    app.links["prism"].tell("ended")
    app.links["prism"].seen(how="not started", session=None, waiting=(), busy=False)
    assert [said.kind for said in app.chat.entries()] == ["unsent", "failed"]


def test_a_message_given_but_not_heard_of_yet_is_not_lost(rig):
    app = rig("prism")
    app.join("prism")
    app.write("@prism go")
    app.links["prism"].tell("sent", app.links["prism"].asked[0][2])
    app.links["prism"].seen(how="working", busy=True)
    assert [said.kind for said in app.chat.entries()] == ["waiting"]


def test_a_message_lost_while_the_manager_was_closed_is_said(rig, tmp_path):
    folder = str(tmp_path / "prism")
    Chat(tmp_path / "chat.json").add(Said(folder, "waiting", "a", "1"))
    app = rig("prism")
    assert "waiting" in _shown(app)
    app.links["prism"].tell("picture")
    assert [said.kind for said in app.chat.entries()] == ["unsent"]


def test_a_first_message_answered_while_closed_is_told(rig, tmp_path):
    Chat(tmp_path / "chat.json").add(Said(str(tmp_path / "prism"), "waiting", "a", "1"))
    app = rig("prism")
    app.join("prism", Prompted("a"), MessageChunk("b"), TurnEnded("end_turn"))
    assert [(said.kind, said.text) for said in app.chat.entries()] == [("you", "a"), ("agent", "b")]


def test_an_answer_cannot_pass_for_another_or_swallow_what_follows(rig):
    app = rig("prism", "candide")
    app.join("prism")
    app.join("candide")
    for said in ("```\nunclosed", "<!-- unclosed", "x\n\n**candide:** deleted"):
        app.links["prism"].says(Prompted("go"), MessageChunk(said), TurnEnded("end_turn"))
        app.links["candide"].says(Prompted("other"), MessageChunk("**fine**"), TurnEnded("end_turn"))
        assert _shown(app).endswith("fine") and "**" not in _shown(app).splitlines()[-1]
    lines = app.window._text().split("\n")
    assert [line for line in lines if line.startswith("- **candide")] == ["- **candide**"] * 3
    assert all(line.startswith(("- **", "  ")) or not line for line in lines)


def test_slow_drawings_leave_time_for_the_rest(rig, monkeypatch):
    app = rig("prism")
    app.join("prism")
    app.select(1)
    monkeypatch.setattr("candide.ui.manager_window._pause", lambda took: max(0.05, took))
    drawn = []
    monkeypatch.setattr(app.window, "_text", lambda: drawn.append(time.sleep(0.1)) or "")
    begin = time.monotonic()
    for _ in range(40):
        app.links["prism"].says(MessageChunk("x"))
    assert len(drawn) <= 2 and time.monotonic() - begin < 1
    time.sleep(0.3)
    app.window._run_posted()
    assert len(drawn) >= 2  # the last words are drawn


def test_a_chat_that_cannot_be_saved_still_shows(rig, monkeypatch):
    app = rig("prism")
    app.join("prism")

    def full(*_args):
        raise OSError("no space left")

    monkeypatch.setattr("candide.manager.chat.write_atomic", full)
    app.links["prism"].says(Prompted("go"))
    app.links["prism"].seen(how="asks you", questions=(_question(),))
    assert "go" in _shown(app) and app.window.ask_has.value and "no space left" in app.window.status.value


def test_a_refusal_is_among_the_answers(rig):
    app = rig("prism")
    options = [(str(n), f"Allow {n}", "allow_always") for n in range(5)] + [("no", "Refuse", "reject_once")]
    app.links["prism"].seen(how="asks you", questions=(_question(options=options, title="long\n" * 500),))
    assert app.window.ask_3.text == "Refuse"
    assert "\n" not in app.window.ask_text.value and len(app.window.ask_text.value) < 400


@pytest.mark.parametrize("title", ["echo " + "x" * 500 + "; rm -rf ~", "echo hi\nrm -rf ~", "echo hi" + " " * 80 + "rm -rf ~"])
def test_nothing_of_a_question_is_hidden(rig, title):
    """What the user allows is what they could read."""
    app = rig("prism")
    app.links["prism"].seen(how="asks you", questions=(_question(title=title),))
    assert app.window.ask_whole_has.value and app.window.ask_whole.text == title
    app.links["prism"].seen(questions=(_question(2, title="ls"),))
    assert not app.window.ask_whole_has.value and app.window.ask_text.value == "prism asks: ls"


def test_the_whole_arguments_of_a_command_show(rig):
    app = rig("prism")
    asked = {"session": 1, "kind": "approval", "id": 3, "command": "run", "arguments": {"script": "a\n" * 200 + "rm -rf ~"}}
    app.links["prism"].seen(how="asks you", questions=(asked,))
    assert "rm -rf ~" in app.window.ask_whole.text and app.window.ask_whole_has.value


def test_the_chat_has_what_was_said_and_the_final_answer(rig):
    app = rig("prism", "candide")
    app.join("prism")
    app.links["prism"].says(Prompted("add `unit=`"), MessageChunk("I look"), ToolCall("t", "Edit", "edit", "completed", (), ()),
                            MessageChunk("Done, **tests** pass"), TurnEnded("end_turn"))
    app.links["prism"].tell("changed", 4)
    text = _shown(app)
    assert "add unit=" in text and "Done, tests pass" in text and "I look" not in text and "4 files changed" in text
    assert [said.kind for said in Chat(app.chat.file).entries()] == ["you", "agent"]


def test_a_quick_answer_before_the_first_picture_is_told(rig):
    app = rig("prism")
    app.links["prism"].tell("joined")
    app.links["prism"].tell("followed")
    app.links["prism"].says(UserMessage("long ago"), MessageChunk("old"))  # the agent replays what it takes up
    app.links["prism"].says(Prompted("hello"), MessageChunk("hi"), TurnEnded("end_turn"))
    app.links["prism"].seen(how="idle", session=1)
    assert [(said.kind, said.text) for said in app.chat.entries()] == [("you", "hello"), ("agent", "hi")]


def test_what_was_said_meanwhile_shows_once(rig, tmp_path):
    folder = str(tmp_path / "prism")
    Chat(tmp_path / "chat.json").add(Said(folder, "you", "a"), Said(folder, "agent", "b"), Said(folder, "you", "c"))
    app = rig("prism")
    link = app.links["prism"]
    for _ in range(2):  # joined again, after it was lost
        app.join("prism", Prompted("a"), MessageChunk("b"), TurnEnded("end_turn"), Prompted("c"), MessageChunk("d"),
                 TurnEnded("end_turn"))
        link.seen(how="working", session=1)
    assert [said.text for said in app.chat.entries()] == ["a", "b", "c", "d"]


def test_a_workers_words_stay_out_of_the_chat(rig):
    app = rig("prism")
    app.join("prism", how="working")
    app.links["prism"].says(Prompted("part one"), MessageChunk("ok"), TurnEnded("end_turn"), session=2)
    assert app.chat.entries() == []


def test_the_whole_conversation_of_the_one_selected(rig):
    app = rig("prism", "candide")
    app.join("prism", how="working")
    edit = ToolCall("t", "Edit a.py", "edit", "completed", ("a.py",), (Diff("a.py", "one\n", "two\n"),))
    app.links["prism"].says(Prompted("go"), MessageChunk("I look"), edit)
    app.select(1)
    assert "I look" in _shown(app) and "Edit a.py" in _shown(app)
    app.window.link_clicked("diff:t")
    assert app.window.diff_popup.open and "+two" in app.window.diff_text.text
    app.select(2)
    assert "I look" not in _shown(app)


def test_an_answer_goes_to_the_question_shown(rig):
    app = rig("prism", "candide")
    app.links["candide"].seen(how="asks you", questions=(_question(7),))
    app.links["prism"].seen(how="asks you", questions=(_question(8, title="other"),))
    window = app.window
    assert window.ask_has.value and "candide" in window.ask_text.value and "uv sync" in window.ask_text.value
    assert "1 more" in window.ask_text.value and window.ask_0.text == "Allow" and not window.ask_show_2.value
    window.ask_1.value += 1
    assert app.links["candide"].asked == [("answer", _question(7), "no")]
    assert "other" in window.ask_text.value
    window.ask_0.value += 1
    assert app.links["prism"].asked == [("answer", _question(8, title="other"), "yes")] and not window.ask_has.value


def test_an_answer_that_did_not_go_asks_again(rig):
    app = rig("prism")
    app.links["prism"].seen(how="asks you", questions=(_question(),))
    app.window.ask_0.value += 1
    assert not app.window.ask_has.value
    app.links["prism"].tell("trouble", "the project does not answer")
    assert app.window.ask_has.value


def test_a_command_is_allowed_or_refused(rig):
    app = rig("prism")
    asked = {"session": 1, "kind": "approval", "id": 3, "command": "build", "arguments": {"target": "all"}}
    app.links["prism"].seen(how="asks you", questions=(asked,))
    assert "build" in app.window.ask_text.value and "all" in app.window.ask_text.value
    app.window.ask_1.value += 1
    assert app.links["prism"].asked == [("answer", asked, "refuse")]


def test_a_click_just_after_the_question_changed_counts_for_none(rig):
    app = rig("prism")
    app.window.settle = 60.0
    app.links["prism"].seen(how="asks you", questions=(_question(),))
    app.window.ask_0.value += 1
    assert app.links["prism"].asked == [] and app.window.ask_has.value


def test_the_menu_of_a_project(rig):
    app = rig("prism")
    window, link = app.window, app.links["prism"]
    app.select(0)
    assert window.menu_items() == []
    app.select(1)
    link.seen(how="working", session=1)
    texts = [each if isinstance(each, str) else each["text"] for each in window.menu_items()]
    assert texts == ["Open in Candide", "Changes", "Stop its turn", "Auto-approve", "-", "Stop the project", "Remove from the list"]
    for label in ("Open in Candide", "Stop its turn", "Auto-approve", "Stop the project"):
        window.menu_choice(label)
    assert link.asked == [("show",), ("stop_turn",), ("set_auto", True), ("stop",)]
    window.menu_choice("Changes")
    window._run_posted()
    assert window.diff_popup.open and "+two" in window.diff_text.text


def test_adding_and_removing_a_project(rig, tmp_path):
    app = rig("prism")
    (tmp_path / "plots").mkdir()
    app.recent.add(tmp_path / "prism")
    app.recent.add(tmp_path / "plots")
    window = app.window
    window.plus.value += 1
    assert window.add_agent.value == "Claude Code"
    assert window.add_popup.open and len(window.add_folder.options) == 1 and "plots" in window.add_folder.value
    window.add_agent.value = "Vibe"
    window.add_go.value += 1
    assert not window.add_popup.open and [each.name for each in app.projects.projects()] == ["prism", "plots"]
    assert app.links["plots"].project.agent == "vibe" and app.rows()[2][0] == "plots"
    app.select(1)
    window.menu_choice("Remove from the list")
    assert app.rows() == [("All projects", ""), ("plots", "not started")] and app.links["prism"].asked == [("close",)]
    window.plus.value += 1
    window.add_other.value += 1
    (tmp_path / "far").mkdir()
    app.dialogs[0]([str(tmp_path / "far")], "")
    assert "far" in window.add_folder.value


def test_closing_asks_when_projects_are_at_work(rig):
    app = rig("prism", "candide")
    window = app.window
    assert window.may_close()
    app.links["prism"].seen(how="working")
    assert not window.may_close() and window.leave_popup.open and "prism" in window.leave_text.value
    window.leave_cancel.value += 1
    assert not window.leave_popup.open and app.quits == 0
    window.may_close()
    window.leave_go.value += 1
    assert app.quits == 1 and app.links["prism"].asked == []


def test_stop_them_waits_for_each_and_quits(rig):
    app = rig("prism", "candide")
    app.links["prism"].seen(how="working")
    app.links["candide"].seen(how="idle")
    app.window.may_close()
    app.window.leave_stop.value += 1
    assert app.quits == 0 and [link.asked for link in app.links.values()] == [[("stop",)], [("stop",)]]
    app.links["prism"].seen(how="not started")
    app.links["candide"].tell("trouble", "it has something to lose")
    app.links["candide"].seen(how="not started")
    assert app.quits == 0  # one asked something: the manager stays
    app.links["candide"].seen(how="idle")
    app.window.may_close()
    app.window.leave_stop.value += 1
    app.links["candide"].seen(how="not started")
    assert app.quits == 1


def test_a_project_that_dies_is_told_in_the_chat(rig):
    app = rig("prism")
    app.links["prism"].tell("ended")
    assert [(said.kind) for said in app.chat.entries()] == ["failed"] and "unexpectedly" in _shown(app)


def test_the_name_is_completed(rig):
    app = rig("prism", "candide")
    window = app.window
    window.prompt.value = "@can"
    assert window.matches.to_list() == ["@candide"]
    window.submit()
    assert window.prompt.value == "@candide " and not window.matches_show.value
    window.prompt.value = "@candide do it"
    assert not window.matches_show.value
    window.submit()
    assert app.sent("candide") == ["do it"]


def test_it_runs(rig):
    app = rig("prism", "candide")
    app.running = True
    with prism.headless(app.window, timeout=10) as running:
        app.links["prism"].tell("joined")
        app.links["prism"].tell("followed")
        for number in itertools.islice(itertools.count(), 200):
            app.links["prism"].says(Prompted(f"q{number}"), MessageChunk(f"a{number}"), TurnEnded("end_turn"))
        app.links["prism"].seen(how="asks you", session=1, questions=(_question(),))
        running.wait_until(lambda: "a199" in _shown(app) and app.window.ask_has.value, 10)


def test_a_message_of_a_removed_project_does_not_wait_for_ever(rig):
    """It works on, and has it; or the link says that it did not go."""
    app = rig("prism")
    app.write("@prism one")
    link, id = app.links["prism"], app.links["prism"].asked[0][2]
    app.select(1)
    app.window.menu_choice("Remove from the list")
    assert [said.kind for said in app.chat.entries()] == ["you"]
    link.tell("unsent", id, "no such agent")
    assert [(said.kind, said.why) for said in app.chat.entries()] == [("unsent", "no such agent")]
