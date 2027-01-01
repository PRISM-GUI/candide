"""The manager's window: its list, chat, questions and prompt, on fake links."""

import dataclasses
import itertools
import re
import threading
import time
from concurrent.futures import Future

import prism
import pytest

from candide.agents.events import Diff, Led, MessageChunk, Option, OptionsChanged, OptionValue, Plan, Prompted, SessionEnded, ToolCall, TurnEnded, UserMessage, WentWith
from candide.agents.history import History, Past
from candide.core.agents import AgentSpec
from candide.core.recent import RecentFolders
from candide.manager import project_list
from candide.manager.chat import Chat, Said
from candide.manager.link import Picture
from candide.manager.news import BY_MANAGER, said_by_user
from candide.manager.kept import Kept
from candide.manager.project_list import ManagerChoice, ProjectList
from candide.ui.agent_transcript import ChatTones
from candide.ui.manager_rows import ProjectRows, Row
from candide.ui.manager_window import ANEW, CLEAR, ITS_AGENT, manager_window

_SPECS = [AgentSpec("claude", "Claude Code", ("claude",)), AgentSpec("vibe", "Vibe", ("vibe",))]


class FakeLink:
    def __init__(self, project, tell):
        self.project, self._tell, self.picture = project, tell, Picture()
        self.asked: list[tuple] = []
        self.began = False  # as the manager agent's
        self.known = ()  # the options its agent had last
        self.conversations: dict[str, list[Past]] = {}  # the manager agent's, by agent
        self.run = lambda: None  # what was posted: with no app running, nothing else does

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **how: self.asked.append((name, *args, *how.items()))

    def known_options(self):
        return self.known

    def past(self, agent):
        return self.conversations.get(agent, [])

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
    monkeypatch.setattr("candide.ui.manager_desk._WAKE_SECONDS", 0.05)
    made, errors = [], []
    prism.on_error(errors.append)  # an observer's error is only printed otherwise

    class Rig:
        def __init__(self, *names, read=None):
            self.links: dict[str, FakeLink] = {}
            self.quits = 0
            self.tools, self.commands = {}, self
            self.running = False
            self.dialogs = []
            self.projects = ProjectList(tmp_path / "projects.json")
            self.recent = RecentFolders(tmp_path / "recent.json")
            for name in names:
                (tmp_path / name).mkdir(exist_ok=True)
                self.projects.add(tmp_path / name, "claude")
            self.chat = Chat(tmp_path / "chat.json")
            self.window = manager_window(
                read or (lambda: Kept(self.projects, self.chat, ManagerChoice(tmp_path / "manager.json"))), link=self._link, manager=self._manager, recent=self.recent, agents=_SPECS,
                choose_files=lambda on_done, **how: self.dialogs.append(on_done), quit=self._quit, settle=0.0,
            )
            made.append(self)
            if read is None:
                self.wait(lambda: self.window.manager is not None)

        def _link(self, project, tell):
            self.links[project.name] = FakeLink(project, tell)
            self.links[project.name].run = lambda: None if self.running else self.window._run_posted()
            return self.links[project.name]

        def _manager(self, project, tell, commands, _agents):
            commands(self)
            return self._link(project, tell)

        def command(self, name, mutating=False, asks=None, always_asks=False, shows=None):  # what the commands are given to
            def run(call):
                self.tools[name] = lambda **args: (asks and asks(args), shows and shows(args), call(**args))[2]

            return run

        def tool(self, name, **args):
            """As the agent calls it: from another thread."""
            done = []

            def call():
                try:
                    done.append(self.tools[f"projects.{name}"](**args))
                except Exception as error:
                    done.append(error)

            thread = threading.Thread(target=call)
            thread.start()
            while thread.is_alive():
                self.window._run_posted()
                thread.join(0.01)
            return done[0]

        def manager(self):
            """It runs, and waits for nothing."""
            self.window.agent_choice.value = "Claude Code"
            self.window._agent_chosen()
            self.join("manager")
            self.links["manager"].began = True
            self.links["manager"].asked.clear()
            return self.links["manager"]

        def woken(self, seconds=2.0):
            """What the manager agent was woken with, one text each time."""
            end = time.monotonic() + seconds
            while not (found := [each[1] for each in self.links["manager"].asked if each[0] == "wake"]) and time.monotonic() < end:
                time.sleep(0.01)
                self.window._run_posted()
            return found

        def wait(self, done, seconds=5.0):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "timed out"
                time.sleep(0.01)
                self.window._run_posted()

        def pass_time(self, seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                time.sleep(0.01)
                self.window._run_posted()

        def _quit(self):
            self.quits += 1

        def rows(self):
            """The whole chat's, then the projects under the manager."""
            rows = self.window.rows_source
            manager = rows.root_at(1)
            nodes = [rows.root_at(0), *(rows.child_at(manager, index) for index in range(rows.child_count(manager)))]
            return [(rows.label(node), rows.note(node)) for node in nodes]

        def select(self, index):
            """0 for all, then the projects."""
            keys = ["all", *(each.folder for each in self.window.followed())]
            self.window.rows.selected = self.window.rows_source.node_of(keys[index])

        def select_manager(self):
            self.window.rows.selected = self.window.rows_source.node_of(self.window.manager.folder)

        def write(self, text):
            self.window.prompt.value = text
            self.window.submit()

        def sent(self, name):
            return [each[1] for each in self.links[name].asked if each[0] == "send"]

        def link(self, words):
            """Clicks the link that says `words`."""
            shown = self.window._text() + self.window._waiting_markdown()
            (target,) = re.findall(rf"\[{re.escape(words)}\]\(<([^>]*)>\)", shown)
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
    return rig.window.chat_text()


def test_the_list_says_how_each_is(rig):
    app = rig("prism", "candide")
    assert app.rows() == [("All projects", ""), ("prism", "not started"), ("candide", "not started")]
    app.links["prism"].seen(how="working", auto=True)
    assert app.rows()[1] == ("prism", "working  auto-approves")
    app.links["candide"].seen(how="asks you", questions=(_question(),))
    assert app.rows()[0] == ("All projects", "1 question") and app.rows()[2] == ("candide", "asks you")


def test_each_chat_opens_in_a_tab_of_its_own_and_once(rig):
    app = rig("prism", "candide")
    window = app.window
    folders = {each.project.name: each.folder for each in window.followed()}
    assert window.chats.to_list() == ["all"]
    app.select(1)
    app.select(2)
    assert window.chats.to_list() == ["all", folders["prism"], folders["candide"]]
    assert window.chat_shown.value == folders["candide"]
    app.select(1)
    assert window.chats.to_list() == ["all", folders["prism"], folders["candide"]]  # shown, not opened again
    assert window.chat_shown.value == folders["prism"]


def test_the_prompt_goes_to_the_agent_of_the_chat_shown(rig):
    app = rig("prism", "candide")
    window = app.window
    app.select(1)
    app.select(2)
    window.chat_shown.value = window.named("prism").folder  # the user clicks its tab
    assert window.to_whom.value == "To prism's agent"
    assert window.rows_source.key_of(window.rows.selected) == window.named("prism").folder  # the list follows
    app.write("go on")
    assert app.sent("prism") == ["go on"] and app.sent("candide") == []
    window.chat_shown.value = "all"
    assert window.to_whom.value == "To the manager"


def test_chats_open_side_by_side_each_drawn(rig):
    app = rig("prism", "candide")
    app.join("prism")
    app.join("candide")
    app.links["prism"].says(Prompted("a"), MessageChunk("prism's words"))
    app.links["candide"].says(Prompted("b"), MessageChunk("candide's words"))
    app.select(1)
    app.select(2)
    window = app.window
    assert "prism's words" in window.chat_text(window.named("prism").folder)
    app.links["prism"].says(MessageChunk(" and more"))
    assert "and more" in window.chat_text(window.named("prism").folder)  # though another is shown
    assert "prism" not in window.chat_text(window.named("candide").folder)


def test_a_closed_chat_goes_and_a_removed_project_closes_its_own(rig):
    app = rig("prism", "candide")
    window = app.window
    app.select(1)
    app.select(2)
    window.chats.erase(1)  # the user closes prism's tab
    assert window.named("prism").folder not in window._pages
    app.select(2)
    window.menu_choice("Remove from the list")
    assert window.chats.to_list() == ["all"]


def _tab(window, key):
    """A chat's tab: its title and the tone of what its agent does."""
    window._retitle()
    shown, _icon, tone = window.layout.tabs.get(key, (window._title(key), "", "normal"))
    return shown, None if tone in ("normal", "muted", "added") else tone  # quiet: the dot said nothing


def test_a_row_tells_what_holds_it():
    source = ProjectRows()
    source.show([Row("all", "All projects", ""), Row("manager", "Manager", "working", parent="all"), Row("p", "p", "", "", parent="manager")])
    assert source.parent(source.node_of("all")) is None  # a row at the top
    assert source.parent(source.node_of("manager")) == source.node_of("all")
    assert source.parent(source.node_of("p")) == source.node_of("manager")


def test_the_manager_is_at_the_root_and_looks_its_own(rig):
    app = rig("prism")
    window, rows = app.window, app.window.rows_source
    manager = rows.root_at(1)
    assert rows.root_count() == 2 and rows.label(manager) == "Manager" and rows.icon(manager) == prism.icons.organization
    assert [rows.label(rows.child_at(manager, index)) for index in range(rows.child_count(manager))] == ["prism"]
    app.select_manager()
    assert _tab(window, window.manager.folder) == ("Manager", None)
    assert window.layout.tabs[window.manager.folder][1] == prism.icons.organization
    assert rows.bold(manager) and rows.label_tone(manager) == "info" and not rows.bold(rows.child_at(manager, 0))
    app.manager().seen(how="working", busy=True)
    assert rows.icon(manager) == prism.icons.organization and rows.tone(manager) == "info"
    assert _tab(window, window.manager.folder) == ("Manager", "info")


def test_a_tab_says_how_its_agent_is(rig):
    app = rig("prism")
    app.select(1)
    folder = app.window.named("prism").folder
    assert _tab(app.window, folder) == ("prism", None)
    app.links["prism"].seen(how="asks you", questions=(_question(),))
    assert app.window.chats.to_list()[1] == folder and _tab(app.window, folder) == ("prism", "warning")


def test_the_workers_of_a_project_are_under_it_with_their_own_chat(rig):
    app = rig("prism")
    app.join("prism", how="working")
    app.links["prism"].says(Prompted("write the tests\nof the parser"), MessageChunk("on it"), session=2)
    window, rows = app.window, app.window.rows_source
    project = rows.child_at(rows.root_at(1), 0)
    (worker,) = [rows.child_at(project, index) for index in range(rows.child_count(project))]
    assert (rows.label(worker), rows.note(worker), rows.tone(worker)) == ("Worker 2", "write the tests of the parser", "info")
    window.rows.selected = worker
    assert "on it" in _shown(app) and _tab(window, window.chat_shown.value) == ("prism · worker 2", "info")
    app.links["prism"].says(TurnEnded("end_turn"), session=2)
    assert rows.tone(worker) == "added"
    app.write("and the docs")
    assert app.sent("prism") == ["and the docs"]  # to the project's agent: a worker is given work by it
    app.join("prism", how="working")  # followed again, it tells of no worker
    assert "no longer tells of this agent" in _shown(app)
    # the list changes: the tab stays, and says why it is empty
    app.window._list_changed()
    assert "no longer tells of this agent" in _shown(app)


def test_a_workers_chat_has_the_look_the_user_chose_as_the_others(rig):
    app = rig("prism")
    app.join("prism", how="working")
    app.window._tones = ChatTones(you="warning")
    app.links["prism"].says(Prompted("write the tests"), MessageChunk("on it"), session=2)
    assert '<div data-tone="warning" data-bubble="right"' in app.window._text(f"{app.window.named('prism').folder} · 2")


def test_a_sub_agent_is_under_the_worker_that_started_it(rig):
    app = rig("prism")
    app.join("prism", how="working")
    app.links["prism"].says(Prompted("lead the work"), session=2)
    app.links["prism"].says(Led(2, "Fake", "from main"), Prompted("write the tests"), session=3)
    rows = app.window.rows_source
    project = rows.child_at(rows.root_at(1), 0)
    (worker,) = [rows.child_at(project, index) for index in range(rows.child_count(project))]
    assert rows.label(worker) == "Worker 2 · leads 1"
    (sub,) = [rows.child_at(worker, index) for index in range(rows.child_count(worker))]
    assert (rows.label(sub), rows.note(sub)) == ("Worker 3 · from main", "write the tests")


def test_a_workers_row_says_how_far_it_is_in_its_plan_and_its_projects_row_rolls_it_up(rig):
    app = rig("prism")
    app.join("prism", how="working")
    app.links["prism"].says(Prompted("write the tests"), Plan((("Read", "completed"), ("Write", "in_progress"))), session=2)
    rows = app.window.rows_source
    project = rows.child_at(rows.root_at(1), 0)
    (worker,) = [rows.child_at(project, index) for index in range(rows.child_count(project))]
    assert rows.note(worker) == "1/2 · Write  write the tests"
    assert rows.note(project).startswith("sub-agents 1/2")


def test_the_chats_are_tabs_of_the_dock(rig):
    app = rig("prism")
    app.running = True
    with prism.headless(app.window, timeout=10) as running:
        app.select(1)
        folder = app.window.named("prism").folder
        running.wait_until(lambda: folder in app.window.layout.shown, 5)
        app.window.chat_shown.value = "all"
        running.wait_until(lambda: "all" in app.window.layout.shown and folder not in app.window.layout.shown, 5)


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


@pytest.mark.parametrize("text", ["@nobody go on", "@prism", "@prism   "])
def test_with_nobody_or_nothing_to_send_the_text_stays(rig, text):
    app = rig("prism")
    app.write(text)
    assert app.links["prism"].asked == [] and app.window.prompt.value == text and "@" in app.window.status.value


def test_a_message_shows_at_once_then_as_said(rig):
    app = rig("prism")
    app.write("@prism hello")
    assert "hello" in _shown(app) and "being sent" in _shown(app)
    (_name, _text, id, *_how), = app.links["prism"].asked
    app.links["prism"].tell("sent", id)
    app.join("prism", how="working", busy=True)
    app.links["prism"].says(Prompted("hello"))
    assert [(said.kind, said.text) for said in app.chat.entries()] == [("you", "hello")]


def _with_it(app, name):
    """What went with each message, by name."""
    return [[each.name for each in dict(how).get("attached", ())] for what, _text, _id, *how in app.links[name].asked if what == "send"]


def test_files_dropped_and_pictures_pasted_go_with_the_message(rig, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    app = rig("prism")
    app.select(1)
    app.window.files_dropped([str(tmp_path / "notes.txt")], 0.0, 0.0)
    app.window._attachments.add_image("image/png", b"one")
    assert app.window.attached_show.value
    app.write("look")
    assert _with_it(app, "prism") == [["notes.txt", "Picture 1"]] and not app.window.attached_show.value
    assert "notes.txt" in _shown(app).replace("\\", "") and "Picture 1" in _shown(app)
    app.join("prism", how="working", busy=True)
    app.links["prism"].says(Prompted("look", attached=(WentWith("notes.txt", "/x/notes.txt"), WentWith("Picture 1"))))
    assert [(said.kind, [each.name for each in said.attached]) for said in app.chat.entries()] == [("you", ["notes.txt", "Picture 1"])]
    assert _shown(app).replace("\\", "").count("notes.txt") == 1


def test_a_file_goes_with_nothing_written_to_a_project_and_to_the_manager(rig, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    app = rig("prism")
    app.manager()
    app.join("prism")
    for name, select in (("prism", lambda: app.select(1)), ("manager", app.select_manager)):
        select()
        app.window.files_dropped([str(tmp_path / "notes.txt")], 0.0, 0.0)
        app.write("")
        assert _with_it(app, name) == [["notes.txt"]]
        app.links[name].seen(how="working", busy=True, session=1)
        app.links[name].says(Prompted(app.sent(name)[0], attached=(WentWith("notes.txt", "/x/notes.txt"),)))
    assert [(said.kind, said.text, len(said.attached)) for said in app.chat.entries()] == [("you", "", 1), ("you", "", 1)]


def test_messages_of_the_same_words_keep_each_its_own_files(rig):
    app = rig("prism")
    first, second = (WentWith("a.txt", "/x/a.txt"),), (WentWith("b.txt", "/x/b.txt"),)
    app.join("prism", Prompted("look", attached=first), MessageChunk("one"), TurnEnded("end_turn"), Prompted("look", attached=second))
    app.chat.add(Said(str(app.links["prism"].project.folder), "waiting", "look", "m1", attached=first))
    app.links["prism"].tell("picture")
    app.links["prism"].says(Prompted("look", attached=first))
    assert app.chat.entries()[-1].attached == first
    assert Chat(app.chat.file).entries() == [] or Chat(app.chat.file).entries()[-1].attached == first


def test_a_picture_is_forgotten_once_its_agent_has_it(rig):
    app = rig("prism")
    app.join("prism")
    for data in (b"one", b"two"):  # two with no words: each is known by its files
        app.window._attachments.add_image("image/png", data, data.decode())
        app.write("@prism")
    assert len(app.window._files) == 2
    app.links["prism"].says(Prompted("", attached=(WentWith("two"),)))
    (left,) = app.window._files.values()
    assert left[0].name == "one" and [said.kind for said in app.chat.entries()] == ["waiting", "you"]


def test_a_drop_on_the_prompt_is_taken_once(rig, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    app, dropped = rig("prism"), [str(tmp_path / "notes.txt")]
    app.window._attachments.dropped_on_prompt(dropped)
    app.window.files_dropped(dropped, 0.0, 0.0)  # as PRISM tells the window after the prompt
    assert len(app.window._attachments.attached) == 1


def test_an_unsent_message_keeps_its_files(rig, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    app = rig("prism")
    app.select(1)
    app.window.files_dropped([str(tmp_path / "notes.txt")], 0.0, 0.0)
    app.window._attachments.add_image("image/png", b"one")
    app.write("look")
    app.links["prism"].tell("unsent", app.links["prism"].asked[0][2], "gone")
    app.link("Send again")
    assert _with_it(app, "prism") == [["notes.txt", "Picture 1"]] * 2
    app.links["prism"].tell("unsent", app.links["prism"].asked[-1][2], "gone")
    app.link("Edit")
    assert [each.name for each in app.window._attachments.attached] == ["notes.txt", "Picture 1"] and app.window.prompt.value == "@prism look"


def test_a_picture_pasted_before_the_window_closed_is_asked_for_again(rig, tmp_path):
    app = rig("prism")
    app.chat.add(Said(str((tmp_path / "prism").resolve()), "unsent", "look", "m1", "gone", attached=(WentWith("a.txt", "/x/a.txt"), WentWith("Picture 1"))))
    app.select(1)
    app.link("Send again")
    assert app.sent("prism") == [] and "Paste it again" in app.window.status.value
    assert [each.name for each in app.window._attachments.attached] == ["a.txt"] and app.window.prompt.value == "@prism look"


def test_files_copied_in_a_file_manager_are_attached_when_pasted(rig, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    app = rig("prism")
    app.running = True
    with prism.headless(app.window, timeout=20) as shown:
        app.window.post(app.window.prompt.focus)
        shown.press_keys(["End"])
        prism._set_clipboard_files([str(tmp_path / "notes.txt")], text="notes.txt")
        prism.paste()
        shown.wait_until(lambda: app.window.attached_show.value, 5)
        app.window.post(lambda: app.window.prompt.simulate_drop([str(tmp_path / "projects.json")]))
        shown.wait_until(lambda: len(app.window._attachments.attached) == 2, 5)
    assert app.window.prompt.value == ""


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


def test_the_message_that_goes_next_is_delivered_now(rig):
    app = rig("prism")
    app.join("prism", how="working", busy=True)
    app.write("@prism first")
    app.write("@prism second")
    for asked in [each for each in app.links["prism"].asked if each[0] == "send"]:
        app.links["prism"].tell("sent", asked[2])
    app.links["prism"].seen(waiting=("first", "second"))
    assert _shown(app).count("Deliver now") == 1 and _shown(app).index("first") < _shown(app).index("Deliver now") < _shown(app).index("second")
    app.link("Deliver now")
    assert app.links["prism"].asked[-1] == ("deliver_now",)


def test_a_turn_stopped_for_a_message_is_not_told_as_finished(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism build it")
    _begin(app, "prism", "build it")
    app.links["prism"].says(MessageChunk("half"), TurnEnded("interrupted"), Prompted("the other way"))
    app.links["prism"].seen(how="working", busy=True)
    assert not app.window.desk.news.pressing
    app.links["prism"].says(MessageChunk("all done"), TurnEnded("end_turn"))
    app.links["prism"].seen(how="idle", busy=False)
    (told,) = app.woken()
    assert "all done" in told and "half" not in told


def test_what_the_agent_says_while_a_message_waits_comes_at_the_end_of_its_chat(rig):
    """A message that waits for the turn is not in the conversation yet: under it, the agent's words would come above
    it, in the middle of what is shown, for as long as the turn lasts."""
    app = rig("prism")
    app.join("prism", Prompted("work long"), MessageChunk("first words"), how="working", busy=True)
    app.select(1)
    app.write("later")
    app.links["prism"].tell("sent", app.links["prism"].asked[0][2])
    app.links["prism"].seen(waiting=("later",))
    app.links["prism"].says(MessageChunk(" and newer words"))
    assert _shown(app).rstrip().endswith("newer words")
    assert "later" not in _shown(app) and "later" in app.window.waiting_text.text and app.window.waiting_show.value
    app.link("Take back")
    assert app.links["prism"].asked[-1] == ("take_back",)
    app.links["prism"].tell("taken", "later")
    app.links["prism"].seen(waiting=())
    assert "taken back" in app.window.waiting_text.text and "later" not in _shown(app)  # still not the agent's
    app.link("Drop")
    assert not app.window.waiting_show.value


def test_new_words_in_the_chat_keep_the_selection(rig):
    """A drawing keeps the selection and the scroll of the chat shown."""
    app = rig("prism")
    app.join("prism", Prompted("work long"), MessageChunk("first words"), how="working", busy=True)
    app.select(1)
    document = app.window._shown_page().document  # each chat has its own: a tab of the dock
    app.wait(lambda: "first words" in _shown(app))
    document.set_selections([((0, 0), (0, 3))])
    app.wait(lambda: document.selection[0] != document.selection[1])
    app.links["prism"].says(MessageChunk(" and newer words"))
    app.wait(lambda: _shown(app).rstrip().endswith("newer words"))
    assert document.selections == [((0, 0), (0, 3))]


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
    monkeypatch.setattr(app.window, "_text", lambda _key=None: drawn.append(time.sleep(0.1)) or "")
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
    app.wait(lambda: "no space left" in app.window.status.value)
    assert "go" in _shown(app) and app.window.ask_has.value


def test_a_slow_disk_does_not_hold_the_window(rig, tmp_path, monkeypatch):
    app = rig("prism", "candide")
    go_on, write = threading.Event(), project_list.write_atomic
    monkeypatch.setattr(project_list, "write_atomic", lambda *given: (go_on.wait(20), write(*given)))
    begin = time.monotonic()
    app.projects.remove(tmp_path / "prism")
    app.projects.add(tmp_path / "prism", "other")
    app.window._choice.choose("other")
    assert time.monotonic() - begin < 2
    go_on.set()
    app.wait(lambda: [each.agent for each in ProjectList(app.projects.file).projects()] == ["claude", "other"])
    app.wait(lambda: ManagerChoice(tmp_path / "manager.json").agent == "other")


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
    app.window.close()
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


def test_a_click_just_after_the_menu_asked_to_trust_counts_for_none(rig):
    app = rig("prism")
    app.links["prism"].seen(how="not trusted")
    app.window.settle = 60.0
    app.select(1)
    app.window.menu_choice("Trust this folder")
    app.window.ask_0.value += 1
    assert ("trust",) not in app.links["prism"].asked and app.window.ask_has.value


def test_the_menu_of_a_project(rig):
    app = rig("prism")
    window, link = app.window, app.links["prism"]
    app.select(0)
    assert window.menu_items() == []
    app.select(1)
    link.seen(how="working", session=1)
    texts = [each if isinstance(each, str) else each["text"] for each in window.menu_items()]
    assert texts == [
        "Open in Candide", "Changes", "Stop its turn", "Auto-approve", "Show Its Chat Again", "-", "Stop the project", "Remove from the list",
    ]
    for label in ("Open in Candide", "Stop its turn", "Auto-approve", "Show Its Chat Again", "Stop the project"):
        window.menu_choice(label)
    assert link.asked == [("show",), ("stop_turn",), ("set_auto", True), ("follow_again",), ("stop",)]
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
    app.wait(lambda: window.add_folder.value)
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
    app.wait(lambda: "far" in (window.add_folder.value or ""))


def test_the_manager_proposes_a_project_and_the_user_reads_which(rig, tmp_path):
    app = rig("prism")
    manager, folder = app.manager(), tmp_path.resolve() / "soc"
    question = {"session": 1, "kind": "approval", "id": 3, "command": "projects.add", "arguments": {"folder": str(folder), "agent": "Vibe", "made": True}}
    manager.seen(how="asks you", questions=(question,))
    window = app.window
    assert window.ask_has.value and f"Add {folder}, a new folder, to your projects, with Vibe?" in window.ask_text.value + window.ask_whole.text
    assert "trust" in window.ask_text.value + window.ask_whole.text
    window._answer(0)
    assert ("answer", question, "allow") in manager.asked
    folder.mkdir()
    window.desk.add(folder, "vibe")
    assert app.rows()[-1][0] == "soc" and list(window.desk.agents()) == ["claude", "vibe"]


def test_the_question_says_from_which_template_and_with_which_answers(rig, tmp_path):
    app = rig("prism")
    asked = {"template": "FPGA board", "folder": str(tmp_path / "soc"), "agent": "Vibe", "answers": {"language": "litex"}}
    app.manager().seen(how="asks you", questions=({"session": 1, "kind": "approval", "id": 3, "command": "projects.new", "arguments": asked},))
    shown = _question_shown(app.window)
    assert "FPGA board" in shown and "language: litex" in shown and str(tmp_path / "soc") in shown and "trust" in shown


def _question_shown(window):
    return window.ask_text.value + window.ask_whole.text if window.ask_has.value else ""


@pytest.mark.parametrize("how", ["added", "chosen", "written to"])
def test_a_folder_is_trusted_from_here(rig, tmp_path, how):
    app = rig() if how == "added" else rig("prism")
    window = app.window
    if how == "added":
        (tmp_path / "prism").mkdir()
        window.add_project(tmp_path / "prism", "claude")
    link = app.links["prism"]
    link.seen(how="not trusted")
    if how == "chosen":
        assert _question_shown(window) == ""  # not before it matters
        app.select(1)
    elif how == "written to":
        app.write("@prism go")
        link.tell("unsent", link.asked[-1][2], "its folder is not trusted yet")
    assert str(tmp_path / "prism") in _question_shown(window) and "trust" in _question_shown(window)
    window._answer(1)
    assert _question_shown(window) == "" and ("trust",) not in link.asked  # not now
    app.select(0)
    app.select(1)
    window._answer(0)
    assert link.asked[-1] == ("trust",) and _question_shown(window) == ""
    assert "Trust this folder" in window.menu_items()
    link.asked.clear()
    window.menu_choice("Trust this folder")  # the list shows no path: the question does
    assert ("trust",) not in link.asked and str(tmp_path / "prism") in _question_shown(window)
    window._answer(0)
    assert link.asked == [("trust",)]
    link.seen(how="not started")
    assert "Trust this folder" not in window.menu_items()


def test_the_agent_used_in_a_folder_is_proposed_once_it_is_read(rig, tmp_path, monkeypatch):
    app = rig()
    for name in ("slow", "other"):
        (tmp_path / name / ".candide").mkdir(parents=True)
        History(tmp_path / name / ".candide" / "agents.kept").prompted("vibe", "c1", "folder", "", "hello")
    read, go_on = History.__init__, threading.Event()

    def slow(self, file, *more):
        go_on.wait(5)
        read(self, file, *more)

    monkeypatch.setattr("candide.ui.manager_window.History.__init__", slow)
    app.recent.add(tmp_path / "slow")
    window = app.window
    window.plus.value += 1
    app.wait(lambda: window.add_folder.value)
    assert window.add_agent.value == "Claude Code"  # the window goes on meanwhile
    go_on.set()
    app.wait(lambda: window.add_agent.value == "Vibe")


def test_a_chat_on_a_disk_that_does_not_answer_holds_nobody(rig, monkeypatch):
    go_on = threading.Event()
    monkeypatch.setattr("candide.manager.chat.write_atomic", lambda *_args: go_on.wait(20))
    monkeypatch.setattr("candide.ui.manager_window._LAST_WRITE_SECONDS", 0.1)
    app = rig("prism")
    app.join("prism")
    begin = time.monotonic()
    app.write("@prism one")
    app.write("@prism two")
    app.window.close()
    assert app.sent("prism") == ["one", "two"] and time.monotonic() - begin < 5
    go_on.set()


def test_the_chat_is_whole_on_the_disk_once_the_window_is_closed(rig, tmp_path):
    app = rig("prism")
    for number in range(30):
        app.write(f"@prism message {number}")
    app.window.close()
    assert [said.text for said in Chat(tmp_path / "chat.json").entries()] == [f"message {number}" for number in range(30)]


def _options(model="opus", effort="low"):
    return OptionsChanged((
        Option("m", "Model", "model", model, (OptionValue("opus", "Opus"), OptionValue("haiku", "Haiku"))),
        Option("e", "Effort", "thought_level", effort, (OptionValue("low", "Low"), OptionValue("high", "High"))),
    ))


def test_the_managers_model_and_effort_are_chosen_under_the_prompt(rig):
    app = rig("prism")
    window, manager = app.window, app.manager()
    assert not window.model_show.value and not window.effort_show.value  # not known before it runs
    manager.says(_options())
    assert window.model_show.value and (window.model.value, window.effort.value) == ("Opus", "Low")
    assert manager.asked == []
    window.model.value = "Haiku"
    window.effort.value = "High"
    assert manager.asked == [("set_option", "m", "haiku"), ("set_option", "e", "high")]
    manager.says(_options("haiku"))  # it refused the effort
    assert (window.model.value, window.effort.value) == ("Haiku", "Low")
    app.select(1)
    assert not window.model_show.value  # the prompt goes to the project's agent
    app.select(0)
    assert window.model_show.value
    manager.says(SessionEnded("it stopped"))
    assert not window.model_show.value


def test_why_the_managers_model_cannot_be_chosen_yet_is_said(rig):
    app = rig("prism")
    window, manager = app.window, app.links["manager"]
    window._show_options()
    assert "right click it" in window.no_model.value and window.no_model_show.value
    window._use("claude")
    assert "once Claude Code has run here" in window.no_model.value
    app.select(1)
    assert not window.no_model_show.value
    app.select(0)
    manager.seen(how="starting")
    assert not window.no_model_show.value
    manager.seen(how="not started")
    manager.known = _options().options
    manager.tell("options")
    assert not window.no_model_show.value and window.model_show.value


def test_the_managers_last_known_model_is_offered_before_it_runs(rig):
    app = rig("prism")
    window, manager = app.window, app.links["manager"]
    manager.known = _options().options
    manager.tell("options")
    assert window.model_show.value and window.model.value == "Opus" and manager.asked == []
    window.model.value = "Haiku"
    assert manager.asked == [("set_option", "m", "haiku")]


def test_a_home_that_does_not_answer_does_not_hold_the_window(rig, tmp_path):
    answers = threading.Event()
    projects, chat = ProjectList(tmp_path / "projects.json"), Chat(tmp_path / "chat.json")
    (tmp_path / "prism").mkdir()
    projects.add(tmp_path / "prism", "claude")

    def read():
        answers.wait(10)
        return Kept(projects, chat, ManagerChoice(tmp_path / "manager.json"))

    app = rig(read=read)
    window = app.window
    with prism.headless(window, timeout=20) as shown:
        app.running = True
        window.post(lambda: app.write("@prism hello"))
        shown.wait_until(lambda: "still being read" in window.status.value, 5)
        assert "Reading your projects" in _shown(app) and window.prompt.value == "@prism hello" and window.may_close()
        window.post(window._ask_add)
        window.post(answers.set)
        shown.wait_until(lambda: window.manager is not None and app.rows() == [("All projects", ""), ("prism", "not started")], 5)
        assert not window.add_popup.open
        window.post(window.submit)
        shown.wait_until(lambda: app.sent("prism") == ["hello"], 5)


def test_a_window_closed_before_its_projects_are_read_leaves_no_agent(rig, tmp_path):
    answers = threading.Event()

    def read():
        answers.wait(10)
        return Kept(ProjectList(tmp_path / "projects.json"), Chat(tmp_path / "chat.json"), ManagerChoice(tmp_path / "manager.json"))

    app = rig(read=read)
    app.window.close()
    answers.set()
    end = time.monotonic() + 5
    while "manager" not in app.links or app.links["manager"].asked != [("close",)]:
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_what_cannot_be_read_ends_the_window_and_is_kept_to_be_said(rig):
    def read():
        raise PermissionError(13, "not yours")

    app = rig(read=read)
    app.wait(lambda: app.quits == 1)
    assert "not yours" in str(app.window.failure)


def test_a_past_conversation_of_the_manager_goes_on(rig):
    app = rig("prism")
    window, manager = app.window, app.manager()
    manager.says(Prompted("fix the axis"), MessageChunk("done"), TurnEnded("end_turn"))
    manager.conversations = {"claude": [Past("claude", "c2", "folder", "", "fix the axis", 2.0), Past("claude", "c1", "folder", "", "the ticks", 1.0)]}
    window._ask_agent()
    now, old, new = window.agent_talk.options
    assert window.agent_talk_show.value and "fix the axis" in now and "the ticks" in old and window.agent_talk.value == now
    window._agent_chosen()
    assert not [each for each in manager.asked if each[0] == "use"]  # as it was
    for chosen, conversation in ((old, "c1"), (new, "")):
        window._ask_agent()
        window.agent_talk.value = chosen
        window._agent_chosen()
        assert manager.asked[-1] == ("use", "claude", conversation)
    window._ask_agent()
    window.agent_choice.value = "Vibe"
    assert not window.agent_talk_show.value  # it has none yet


def test_what_an_older_conversation_says_again_does_not_come_in_the_chat(rig):
    app = rig("prism")
    manager = app.manager()
    manager.says(Prompted("go on"), MessageChunk("done"), TurnEnded("end_turn"))
    manager.conversations = {"claude": [Past("claude", "c2", "folder", "", "go on", 2.0), Past("claude", "c1", "folder", "", "old", 1.0)]}
    app.window._ask_agent()
    app.window.agent_talk.value = app.window.agent_talk.options[1]
    app.window._agent_chosen()
    manager.says(UserMessage("go on"), MessageChunk("an old answer"), session=2)
    manager.seen(session=2)
    assert "an old answer" not in _shown(app)
    manager.says(Prompted("and now"), MessageChunk("a new answer"), TurnEnded("end_turn"), session=2)
    assert "a new answer" in _shown(app) and "an old answer" not in _shown(app)


@pytest.mark.parametrize("how", ["link", "menu", "typed", "popup"])
def test_the_manager_starts_over_with_an_empty_chat(rig, how):
    app = rig("prism")
    window, manager = app.window, app.manager()
    manager.conversations = {"claude": [Past("claude", "c1", "folder", "", "fix the axis", 1.0)]}
    manager.says(Prompted("fix the axis"), MessageChunk("the old answer"), TurnEnded("end_turn"))
    manager.seen(session=1, how="idle")
    window._open_chat(window.manager.folder)
    assert "the old answer" in _shown(app) and window.anew_show.value and ANEW in window.menu_items()
    if how == "link":
        window.anew.value += 1
    elif how == "menu":
        window.menu_choice(ANEW)
    elif how == "typed":
        app.write("/clear")
    else:
        window._ask_agent()
        window.agent_talk.value = window.agent_talk.options[-1]
        window._agent_chosen()
    assert manager.asked == [("use", "claude", "")]
    manager.says(MessageChunk("late words"), SessionEnded("stopped"))  # of the one that is stopped
    manager.seen(session=None, how="not started")
    assert "answer" not in _shown(app) and "late words" not in _shown(app) and "fix the axis" not in _shown(app)
    assert app.chat.entries() == [] and not window.anew_show.value
    manager.says(Prompted("and now"), MessageChunk("a new answer"), TurnEnded("end_turn"), session=2)
    manager.seen(session=2, how="idle")
    assert "a new answer" in _shown(app) and "old answer" not in _shown(app)


def test_the_chat_of_all_the_projects_is_cleared_but_not_what_is_on_its_way(rig):
    app = rig("prism")
    window, project = app.window, app.links["prism"]
    app.join("prism")
    project.says(Prompted("fix the axis"), MessageChunk("done"), TurnEnded("end_turn"))
    project.seen(session=1, how="idle")
    app.select(0)
    assert "done" in _shown(app) and window.menu_items() == [CLEAR] and CLEAR in window._chat_menu_items()
    app.write("@prism the ticks")
    window._chat_menu_choice(CLEAR)
    assert [(said.kind, said.text) for said in app.chat.entries()] == [("waiting", "the ticks")]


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
    assert app.quits == 0 and [app.links[name].asked for name in ("prism", "candide")] == [[("stop",)], [("stop",)]]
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
    assert window.matches.text.split() == ["@candide"] and window.matches_show.value
    window.submit()
    assert window.prompt.value == "@candide " and not window.matches_show.value
    window.prompt.value = "@"
    names = window.matches.text.split()
    assert set(names) == {"@manager", "@prism", "@candide"}
    assert window._key("Down") and [span[2] for span in window.matches.spans(0)] == ["link", "strong", "link"]
    window._match_clicked("pick:2")
    assert window.prompt.value == f"{names[2]} "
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


# The manager agent


def _work(app, name, text, answer, session=1):
    """What was sent to `name` is done."""
    app.links[name].tell("sent", app.links[name].asked[-1][2])
    app.links[name].says(Prompted(text), session=session)
    app.links[name].seen(how="working", busy=True)
    app.links[name].says(MessageChunk(answer), TurnEnded("end_turn"), session=session)
    app.links[name].seen(how="idle", busy=False)


def test_the_first_message_to_the_manager_asks_which_agent(rig, tmp_path):
    app = rig("prism")
    app.write("fix the axis everywhere")
    assert app.window.agent_popup.open and app.window.prompt.value and not app.sent("manager")
    app.window.agent_choice.value = "Vibe"
    app.window.agent_go.value += 1
    assert app.sent("manager") == ["fix the axis everywhere"] and app.window.prompt.value == ""
    assert ("use", "vibe", None) in app.links["manager"].asked and not app.window.agent_popup.open
    app.write("@manager and the ticks")
    assert app.sent("manager")[1:] == ["and the ticks"]
    app.window.close()
    again = rig("prism")
    again.write("go")
    assert again.sent("manager") == ["go"] and not again.window.agent_popup.open


def test_the_manager_gives_work_and_is_woken_with_the_answer(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    assert "prism: working" in app.tool("send", project="prism", text="add unit=")
    assert "manager → prism" in _shown(app) and "add unit=" in _shown(app)
    assert "working" in app.tool("list")
    (sent,) = app.sent("prism")
    assert sent.startswith(BY_MANAGER)
    _work(app, "prism", sent, "Done")
    (told,) = app.woken()
    assert "> Done" in told and "prism" in told and said_by_user(told) == ""
    assert "> Done" in app.tool("read", project="prism") and "prism: idle" in app.tool("list")
    manager.says(Prompted(told), MessageChunk("All is done"), TurnEnded("end_turn"))
    assert _shown(app).endswith("All is done") and "From Candide" not in _shown(app)


def test_two_that_end_together_wake_it_once(rig, monkeypatch):
    app = rig("prism", "candide")
    monkeypatch.setattr("candide.ui.manager_desk._WAKE_SECONDS", 0.5)  # a slow computer takes a while from one to the other
    app.manager()
    for name in ("prism", "candide"):
        app.join(name)
        app.write(f"@{name} go")
        _work(app, name, "go", f"{name} did it")
    (told,) = app.woken(5)
    assert "prism did it" in told and "candide did it" in told


def test_an_answer_it_read_does_not_wake_it(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.tool("send", project="prism", text="go")
    _work(app, "prism", app.sent("prism")[0], "Done")
    app.tool("read", project="prism")
    assert app.woken(0.3) == []


def test_turns_in_the_projects_own_window_do_not_wake_it(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    app.links["prism"].says(Prompted("by hand"), MessageChunk("ok"), TurnEnded("end_turn"))
    assert app.woken(0.3) == []
    app.write("what now?")
    assert "by hand" in manager.asked[-1][1] and said_by_user(manager.asked[-1][1]) == "what now?"


def test_it_is_told_of_a_question_and_of_a_failure(rig):
    app = rig("prism", "candide")
    app.manager()
    app.join("prism")
    app.write("@prism go")
    app.links["prism"].tell("sent", app.links["prism"].asked[-1][2])
    app.links["prism"].says(Prompted("go"))
    app.links["prism"].seen(how="asks you", busy=True, questions=(_question(),))
    app.write("@candide go")
    app.links["candide"].tell("unsent", app.links["candide"].asked[-1][2], "its folder is not trusted")
    (told,) = app.woken()
    assert "uv sync" in told and "not trusted" in told
    assert "waits for the user" in app.tool("wait", projects=["prism"], seconds=5)


def test_the_manager_that_was_never_written_to_is_not_woken(rig):
    app = rig("prism")
    app.join("prism")
    app.write("@prism go")
    _work(app, "prism", "go", "Done")
    assert app.woken(0.3) == []


def test_it_waits_for_its_own_turn_to_end(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    manager.seen(how="working", busy=True)
    app.write("@prism go")
    _work(app, "prism", "go", "Done")
    assert app.woken(0.3) == []
    manager.seen(how="idle", busy=False)
    assert len(app.woken()) == 1


def test_it_stops_when_nobody_is_there(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.window.desk.news.__init__(most_wakes=1)
    for _ in range(3):
        app.tool("send", project="prism", text="go")
        _work(app, "prism", app.sent("prism")[-1], "Done")
        app.pass_time(0.2)
    assert len(app.woken()) == 1 and _shown(app).count("write to it to go on") == 1
    app.write("go on")
    assert "> Done" in app.links["manager"].asked[-1][1]


def test_stopping_all_starts_nothing_again(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism", how="working")
    app.window.leave_stop.value += 1
    assert ("stop_turn",) in manager.asked
    assert "stopping" in str(app.tool("send", project="prism", text="go"))
    assert not app.sent("prism")


def test_what_the_manager_asks_shows_too(rig):
    app = rig("prism")
    manager = app.manager()
    manager.seen(how="asks you", questions=(_question(),))
    assert "manager asks" in app.window.ask_text.value
    app.window.ask_0.value += 1
    assert manager.asked[-1] == ("answer", _question(), "yes")


def test_the_menu_of_the_manager(rig):
    app = rig("prism")
    window, manager = app.window, app.links["manager"]
    app.select_manager()
    assert window.menu_items() == [ITS_AGENT]
    app.manager()
    manager.seen(how="working", busy=True)
    assert [each if isinstance(each, str) else each["text"] for each in window.menu_items()] == [
        "Stop its turn", "Auto-approve", ITS_AGENT]
    window.menu_choice(ITS_AGENT)
    assert window.agent_popup.open and window.agent_choice.value == "Claude Code"
    window.agent_choice.value = "Vibe"
    window.agent_go.value += 1
    assert manager.asked[-1] == ("use", "vibe", None)


def test_a_message_of_the_manager_goes_again_as_its_own(rig):
    app = rig("prism")
    app.manager()
    app.tool("send", project="prism", text="go")
    app.links["prism"].tell("unsent", app.links["prism"].asked[-1][2], "gone")
    app.link("Edit")
    assert app.window.prompt.value == "@prism go"


def _begin(app, name, text, session=1):
    """What was sent to `name` is being worked on."""
    app.links[name].tell("sent", app.links[name].asked[-1][2])
    app.links[name].says(Prompted(text), session=session)
    app.links[name].seen(how="working", busy=True)


def test_a_turn_that_fails_is_not_told_with_the_answer_of_the_one_before(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _work(app, "prism", "a", "tests pass, all done")
    app.woken()
    app.links["manager"].asked.clear()
    app.write("@prism b")
    _begin(app, "prism", "b")
    app.links["prism"].says(TurnEnded("error"))
    app.links["prism"].seen(how="idle", busy=False)
    (told,) = app.woken()
    assert "error" in told and "tests pass" not in told
    read = app.tool("read", project="prism")
    assert "error" in read and "tests pass" not in read


def test_what_two_turns_said_is_read_at_once(rig):
    app = rig("prism")
    app.manager().seen(how="working", busy=True)
    app.join("prism")
    for text, answer in (("a", "first answer"), ("b", "second answer")):
        app.write(f"@prism {text}")
        _work(app, "prism", text, answer)
    read = app.tool("read", project="prism")
    assert "first answer" in read and read.count("second answer") == 1


def test_what_the_user_accepted_goes_as_their_own_words(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.tool("send", project="prism", text="from me")
    app.tool("send", project="prism", text="yes, push", as_user=True)
    assert app.sent("prism") == [f"{BY_MANAGER}from me", "yes, push"]


def test_the_question_to_speak_as_the_user_shows_it_all(rig):
    app = rig("prism")
    said = {"project": "prism", "folder": "/home/me/prism", "text": "yes\nand push to the fork", "urgent": False, "as_user": True}
    app.manager().seen(how="asks you", questions=({"session": 1, "kind": "command", "id": 1, "command": "projects.send", "arguments": said},))
    whole = app.window.ask_whole.text
    assert app.window.ask_whole_has.value and "as your own words" in whole and "  yes\n  and push to the fork" in whole and "/home/me/prism" in whole


def test_a_report_is_read_while_the_next_turn_goes_on(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _work(app, "prism", "a", "first answer")
    app.write("@prism b")
    _begin(app, "prism", "b")
    read = app.tool("read", project="prism")
    assert "prism: working" in read and "first answer" in read and "Turn 2 has nothing to read yet" in read


def test_messages_held_after_a_stopped_turn_are_said_to_be(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    app.write("@prism b")
    app.links["prism"].tell("sent", app.links["prism"].asked[-1][2])
    app.links["prism"].seen(waiting=("b",))
    app.links["prism"].says(TurnEnded("cancelled"))
    app.links["prism"].seen(how="idle", busy=False)
    (told,) = app.woken()
    assert "the user stopped it" in told and "held" in told
    assert "prism: idle" in app.tool("list") and "held" in app.tool("list")
    assert "held" in app.tool("wait", projects=["prism"], seconds=1)


def test_one_that_stopped_answering_and_is_gone_is_told(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    app.links["prism"].seen(how="not answering")
    app.links["prism"].seen(how="not started", busy=False, session=None)
    (told,) = app.woken()
    assert "prism" in told and "not started" in app.tool("list")


def test_a_second_message_that_does_not_go_leaves_the_first_ones_end_to_tell(rig):
    app = rig("prism")
    app.manager().seen(how="working", busy=True)
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    app.write("@prism b")
    app.links["prism"].tell("unsent", app.links["prism"].asked[-1][2], "it does not answer")
    app.links["prism"].says(MessageChunk("a is done"), TurnEnded("end_turn"))
    app.links["prism"].seen(how="idle", busy=False)
    app.links["manager"].seen(how="idle", busy=False)
    (told,) = app.woken()
    assert "a is done" in told and "does not answer" in told


@pytest.mark.parametrize("by_manager", [False, True])
def test_work_that_went_on_without_the_window_is_told(rig, by_manager):
    first = rig("prism")
    first.manager()
    first.join("prism")
    if by_manager:
        first.tool("send", project="prism", text="a")
    else:
        first.write("@prism a")
    sent = first.sent("prism")[0]
    _begin(first, "prism", sent)
    first.window.close()
    app = rig("prism")
    app.manager()
    app.join("prism", Prompted("old"), TurnEnded("end_turn"), Prompted(sent), how="working", busy=True)
    assert "prism: working" in app.tool("list")
    app.links["prism"].says(MessageChunk("Done"), TurnEnded("end_turn"))
    app.links["prism"].seen(how="idle", busy=False)
    assert "> Done" in app.woken()[0]


def test_work_that_ended_while_its_connection_was_lost_is_told(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    app.links["prism"].seen(how="not answering")
    app.join("prism", Prompted("a"), MessageChunk("Done"), TurnEnded("end_turn"), busy=False)
    assert "> Done" in app.woken()[0]


def test_news_go_with_a_message_only_when_it_goes(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    manager.seen(how="working", busy=True)
    app.write("@prism a")
    _work(app, "prism", "a", "Done")
    app.write("also x")
    prompt = app.sent("manager")[-1]
    assert "> Done" in prompt
    manager.tell("sent", manager.asked[-1][2])
    manager.seen(waiting=("also x",))
    manager.tell("taken", "also x")
    manager.seen(waiting=(), how="idle", busy=False)
    assert "> Done" in app.woken()[0]


def test_a_wake_that_fails_loses_nothing(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    app.write("@prism a")
    _work(app, "prism", "a", "Done")
    assert app.woken()
    manager.asked.clear()
    manager.tell("unwoken")
    app.write("what now?")
    assert "> Done" in app.sent("manager")[-1]


def test_a_manager_the_user_stopped_waits_for_the_user(rig):
    app = rig("prism")
    manager = app.manager()
    app.join("prism")
    manager.seen(how="working", busy=True)
    app.write("@prism a")
    app.select_manager()
    app.window.menu_choice("Stop its turn")
    _work(app, "prism", "a", "Done")
    manager.seen(how="idle", busy=False)
    assert app.woken(0.3) == []
    app.write("@manager go on")
    assert "> Done" in app.sent("manager")[-1]


def test_a_manager_that_sends_without_end_is_refused(rig, monkeypatch):
    monkeypatch.setattr("candide.manager.news.MOST_SENDS", 3)
    app = rig("prism")
    app.manager()
    app.join("prism")
    for _ in range(3):
        assert "prism" in app.tool("send", project="prism", text="go")
    for _ in range(2):
        assert "user" in str(app.tool("send", project="prism", text="go"))
    assert len(app.sent("prism")) == 3 and _shown(app).count("write to it to go on") == 1
    app.write("@manager go on")
    app.tool("send", project="prism", text="go")
    assert len(app.sent("prism")) == 4


def test_a_message_with_candides_own_words_in_it_is_known_again(rig):
    from candide.manager.news import News

    news = News()
    news.note("x")
    pasted = "look: " + news.take("hidden") + "\nmore"
    app = rig("prism")
    app.join("prism")
    app.write(f"@prism {pasted}")
    _begin(app, "prism", pasted)
    assert app.chat.entries()[-1].kind == "you" and "more" in _shown(app)
    manager = app.manager()
    app.write(f"@manager {pasted}")
    manager.tell("sent", manager.asked[-1][2])
    manager.says(Prompted(app.sent("manager")[-1]))
    assert app.chat.of(app.window.manager.folder)[-1].text == pasted


def test_the_managers_message_shows_whole_whatever_it_writes(rig):
    from candide.manager.news import News

    news = News()
    news.note("x")
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.tool("send", project="prism", text="tidy up" + news.take("") + "\nand delete all")
    _begin(app, "prism", app.sent("prism")[0])
    assert "delete all" in _shown(app)


def test_a_message_to_the_manager_that_waited_when_the_window_closed_is_not_sent(rig):
    first = rig("prism")
    manager = first.manager()
    first.write("@manager go")
    manager.tell("sent", manager.asked[-1][2])
    first.window.close()
    app = rig("prism")
    assert "Send again" in app.window._text()


def test_one_at_work_is_not_stopped_by_the_manager(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    assert "at work" in app.tool("stop", project="prism") and ("stop",) not in app.links["prism"].asked
    app.links["prism"].says(TurnEnded("end_turn"))
    app.links["prism"].seen(how="idle", busy=False)
    app.tool("stop", project="prism")
    assert ("stop",) in app.links["prism"].asked


def test_an_answered_question_is_no_news(rig):
    app = rig("prism")
    app.manager().seen(how="working", busy=True)
    app.join("prism")
    app.write("@prism a")
    _begin(app, "prism", "a")
    app.links["prism"].seen(how="asks you", questions=(_question(1, title="first one"), _question(2, title="second one")))
    app.links["prism"].seen(questions=(_question(2, title="second one"),))
    app.links["manager"].seen(how="idle", busy=False)
    (told,) = app.woken()
    assert "second one" in told and "first one" not in told


def test_a_call_nobody_waits_for_any_more_does_nothing(rig, monkeypatch):
    monkeypatch.setattr("candide.ui.manager_desk._RUN_SECONDS", 0.05)
    app = rig("prism")
    with pytest.raises(RuntimeError):
        app.window.desk.run(lambda: app.window.desk.send("prism", "go", False))
    app.window._run_posted()
    assert app.sent("prism") == []


def test_sent_again_is_the_users_word(rig):
    app = rig("prism")
    manager = app.manager()
    app.write("@manager go")
    manager.tell("unsent", manager.asked[-1][2], "no")
    app.window.desk.news.hold()
    app.link("Send again")
    assert not app.window.desk.news.held


def test_only_what_the_user_said_or_approved_goes_to_one_on_auto_approve(rig):
    app = rig("prism")
    app.manager()
    app.join("prism")
    app.tool("send", project="prism", text="a")
    assert app.links["prism"].asked[-1][-1] == ("if_it_asks", True)
    app.links["prism"].seen(auto=True)  # then the command itself asked
    app.tool("send", project="prism", text="b")
    assert app.links["prism"].asked[-1][-1] == ("if_it_asks", False)
    app.write("@prism c")
    assert app.links["prism"].asked[-1][-1] == ("if_it_asks", False)


def test_a_chat_shown_again_is_told_from_its_start(rig):
    app = rig("prism")
    app.join("prism", Prompted("go"), MessageChunk("done it"), TurnEnded("end_turn"))
    app.select(1)
    app.window.menu_choice("Show Its Chat Again")
    assert app.links["prism"].asked[-1] == ("follow_again",)
    app.join("prism", Prompted("go"), MessageChunk("done it"), TurnEnded("end_turn"))  # what the link then tells
    assert _shown(app).count("done it") == 1 and _shown(app).rstrip().endswith("done it")


def test_a_list_that_cannot_be_read_is_said(rig, tmp_path):
    (tmp_path / "projects.json").write_text("[{broken")
    app = rig()
    assert str(tmp_path / "projects.json") in app.window.status.value
