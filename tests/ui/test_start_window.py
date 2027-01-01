"""`candide` with no folder: the start window offers Open Folder… and the recent folders; the
dialog and the end of the run are fakes."""

import pathlib
import threading

import prism
import pytest

from candide.agents.door import DoorError, Gone
from candide.core.recent import RecentFolders
from candide.core.new_project import Generated
from candide.core.first_start import is_first
from candide.core.registry import Entry, the_folder
from candide.core.settings import user_only
from candide.core.setup import Check
from candide.core.trust import Trust

from candide.plugins.clone import CloneError
from candide.plugins.github_model import RemoteRepository
from candide.ui.prism_features import prism_has
from candide.ui.start_window import shown, start_window


@pytest.fixture
def folders(tmp_path):
    made = [tmp_path / name for name in ("one", "two")]
    for folder in made:
        folder.mkdir()
    recent = RecentFolders(tmp_path / "recent.json")
    for folder in made:
        recent.add(folder)
    return recent, made


class Fakes:
    def __init__(self):
        self.asked: list[dict] = []
        self.quits = 0
        self.on_done = None

    def choose_files(self, on_done, **how):
        self.on_done = on_done
        self.asked.append(how)

    def quit(self):
        self.quits += 1


def _window(recent, **how):
    fakes = Fakes()
    return start_window(recent, choose_files=fakes.choose_files, quit=fakes.quit, entries=lambda: [], **how), fakes


def test_the_recent_folders_are_listed_newest_first(folders):
    recent, (one, two) = folders
    window, _ = _window(recent)
    rows = window.recent_rows
    assert [(rows.label(n), rows.note(n)) for n in range(2)] == [("two", shown(two.parent)), ("one", shown(one.parent))]


def test_a_folder_under_home_shows_with_a_tilde(monkeypatch, tmp_path):
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)
    assert shown(tmp_path / "code" / "x") == "~/code/x"
    assert shown(tmp_path) == "~"
    assert shown(pathlib.Path("/elsewhere")) == str(pathlib.Path("/elsewhere"))


def test_choosing_a_recent_folder_opens_it(folders):
    recent, (one, two) = folders
    window, fakes = _window(recent)
    with prism.headless(window, timeout=10) as app:
        window.recent.selected = 1
        app.wait_until(lambda: fakes.quits == 1, 5)
    assert window.chosen == one


def test_a_folder_open_in_another_window_is_said_here_and_can_be_tried_again(folders):
    recent, (one, _two) = folders
    window, fakes = _window(recent)
    open_now = [Entry(the_folder(one), 1)]
    window.entries = lambda: open_now
    with prism.headless(window, timeout=10) as app:
        window.recent.selected = 1
        app.wait_until(lambda: "one is open in another Candide window" in window.message.value, 5)
        assert window.chosen is None and not fakes.quits
        open_now.clear()
        app.wait_until(lambda: window.recent.selected != 1, 5)
        window.recent.selected = 1
        app.wait_until(lambda: fakes.quits == 1, 5)
    assert window.chosen == one


def test_a_folder_that_works_in_the_background_opens(folders):
    recent, (one, _two) = folders
    window, fakes = _window(recent)
    window.entries = lambda: [Entry(the_folder(one), 1, "somewhere")]
    window.open(one)
    assert window.chosen == one and fakes.quits == 1


def test_open_folder_asks_for_a_folder_and_opens_the_one_picked(folders, tmp_path):
    recent, _ = folders
    window, fakes = _window(recent)
    with prism.headless(window, timeout=10) as app:
        window.open_button.value += 1
        app.wait_until(lambda: fakes.asked, 5)
        assert fakes.asked[0]["kind"] == "folder"
        fakes.on_done([str(tmp_path / "one")], "")
    assert window.chosen == tmp_path / "one"
    assert fakes.quits == 1


def test_a_dropped_folder_opens_and_a_file_too(folders, tmp_path):
    recent, (one, _two) = folders
    window, fakes = _window(recent)
    window.dropped([str(tmp_path / "gone.txt")], 0, 0)
    assert window.chosen is None and "gone.txt" in window.message.value
    window.dropped([str(one)], 0, 0)
    assert window.chosen == one and fakes.quits == 1
    file = tmp_path / "file.txt"
    file.touch()
    window.dropped([str(file)], 0, 0)
    assert window.chosen == file and fakes.quits == 2


def test_a_dropped_file_of_a_project_open_elsewhere_is_said(folders):
    recent, (one, _two) = folders
    window, fakes = _window(recent)
    (one / "a.py").touch()
    window.entries = lambda: [Entry(the_folder(one), 1)]
    window.dropped([str(one / "a.py")], 0, 0)
    assert "one is open in another Candide window" in window.message.value and not fakes.quits


def test_a_cancelled_dialog_opens_nothing(folders):
    recent, _ = folders
    window, fakes = _window(recent)
    window.open_button.value += 1
    window.picked([], "")
    assert window.chosen is None
    assert fakes.quits == 0


def test_a_dialog_error_is_shown_and_opens_nothing(folders):
    recent, _ = folders
    window, fakes = _window(recent)
    window.picked([], "no file dialogs here")
    assert window.message.value == "no file dialogs here"
    assert window.chosen is None
    assert fakes.quits == 0


def test_with_no_recent_folder_there_is_no_list(tmp_path):
    window, _ = _window(RecentFolders(tmp_path / "none.json"))
    assert not window.has_recent.value and window.message.value == ""


def test_a_project_made_here_opens_in_place_of_this_window(folders, tmp_path):
    recent, (one, _two) = folders
    window, fakes = _window(recent)
    with prism.headless(window, timeout=30) as app:
        window.new_button.value += 1
        app.wait_until(lambda: window.np_list_popup.open, 5)
        titles = window.np_list.to_list()
        window.np_list.selected = titles.index("Python package")
        app.wait_until(lambda: window.np_form_popup.open, 5)
        app.wait_until(lambda: pathlib.Path(window.np_dest.value).parent == one.parent, 5)  # where the last folder is
        window.np_dest.value = str(tmp_path / "made")
        window.np_create.value += 1
        app.wait_until(lambda: fakes.quits == 1, 20)
    assert window.chosen == tmp_path / "made" and (window.chosen / "pyproject.toml").exists()
    assert Trust().trusts(window.chosen)  # its template is Candide's own
    window.close()


def test_a_project_made_here_takes_its_note_to_the_window_that_opens(folders, tmp_path, monkeypatch):
    recent, _ = folders
    window, fakes = _window(recent)

    def generate(template, dest, answers, *, unsafe=False, version=None):
        dest.mkdir(parents=True)
        return Generated(dest, "git failed: no first commit")

    monkeypatch.setattr("candide.ui.new_project.generate", generate)
    with prism.headless(window, timeout=30) as app:
        window.new_button.value += 1
        app.wait_until(lambda: window.np_list_popup.open, 5)
        window.np_list.selected = window.np_list.to_list().index("Python package")
        app.wait_until(lambda: window.np_form_popup.open, 5)
        window.np_dest.value = str(tmp_path / "made")
        window.np_create.value += 1
        app.wait_until(lambda: fakes.quits == 1, 20)
    assert (window.chosen, window.note) == (tmp_path / "made", "git failed: no first commit")
    window.close()


def test_the_folder_a_clone_goes_in_is_read_off_the_windows_thread(folders, monkeypatch):
    recent, (one, _two) = folders
    fakes, gate, read_on = Fakes(), threading.Event(), []
    usual = recent.usual_parent

    def slow():
        read_on.append(threading.current_thread().name)
        gate.wait(10)
        return usual()

    monkeypatch.setattr(recent, "usual_parent", slow)
    window = start_window(recent, choose_files=fakes.choose_files, quit=fakes.quit, entries=lambda: [])
    with prism.headless(window, timeout=20) as app:
        assert window.chosen is None  # the window is there, the folder unread
        app.wait_until(lambda: read_on, 5)
        assert all(name.startswith("candide-clone") for name in read_on)
        gate.set()
        app.wait_until(lambda: window.cl_parent.value == f"Into {shown(one.parent)}", 10)
    window.close()


def test_a_template_that_cannot_be_read_says_so_here(folders, tmp_path):
    window, fakes = _window(folders[0])
    with prism.headless(window, timeout=30) as app:
        window.new_button.value += 1
        app.wait_until(lambda: window.np_list_popup.open, 5)
        window.np_source.value = str(tmp_path / "nothing-here")
        window.np_next.value += 1
        app.wait_until(lambda: "Could not read" in window.np_list_message.value, 15)
        assert not fakes.quits
    window.close()


class FakeGitHub:
    def __init__(self, problem=None):
        self._problem = problem

    def problem(self):
        return self._problem

    def repositories(self):
        return [
            RemoteRepository("alice/tool", "A hammer", False),
            RemoteRepository("org/plots", "Draws", True),
        ]


class FakeClone:
    """Waits for `go`, then makes the folder; or ends by `cancel`."""

    made: list = []

    def __init__(self, address, parent):
        self.address, self.folder = address, parent / "cloned"
        self.go, self.cancelled = threading.Event(), False
        FakeClone.made.append(self)

    def run(self):
        assert self.go.wait(10)
        if self.cancelled:
            raise CloneError("Cancelled")
        self.folder.mkdir()
        return self.folder

    def cancel(self):
        self.cancelled = True
        self.go.set()


@pytest.fixture
def cloning(folders, monkeypatch):
    monkeypatch.setattr("candide.ui.clone_form.Clone", FakeClone)
    FakeClone.made = []
    fakes = Fakes()
    window = start_window(folders[0], choose_files=fakes.choose_files, quit=fakes.quit, github=FakeGitHub())
    yield window, fakes
    window.close()


def test_a_repository_is_searched_cloned_and_opened(cloning, tmp_path):
    window, fakes = cloning
    with prism.headless(window, timeout=20) as app:
        window.cl_open.value += 1
        app.wait_until(lambda: len(window.cl_list.to_list()) == 2, 5)
        assert window.cl_list.to_list()[1] == "org/plots (private) — Draws"
        assert window.cl_parent.value == f"Into {shown(tmp_path)}"  # where the last folder is
        window.cl_query.value = "HAMMER"
        app.wait_until(lambda: len(window.cl_list.to_list()) == 1, 5)
        window.cl_go.value += 1
        app.wait_until(lambda: FakeClone.made and not window.cl_idle.value, 5)
        assert FakeClone.made[0].address == "alice/tool"
        FakeClone.made[0].go.set()
        app.wait_until(lambda: fakes.quits == 1, 5)
    assert window.chosen == tmp_path / "cloned"


def test_an_open_choice_clones_nothing(cloning):
    window, _ = cloning
    with prism.headless(window, timeout=20) as app:
        window.cl_open.value += 1
        app.wait_until(lambda: len(window.cl_list.to_list()) == 2, 5)
        for typed in ("", "tool plots", "o"):  # everything, nothing, both
            window.cl_message.value = ""
            window.cl_query.value = typed
            window.cl_go.value += 1
            app.wait_until(lambda: window.cl_message.value.startswith("Choose a repository"), 5)
    assert FakeClone.made == []


def test_a_picked_repository_fills_the_field(cloning):
    window, _ = cloning
    with prism.headless(window, timeout=20) as app:
        window.cl_open.value += 1
        app.wait_until(lambda: len(window.cl_list.to_list()) == 2, 5)
        window.cl_list.selected = 1
        app.wait_until(lambda: window.cl_query.value == "org/plots", 5)


def test_a_cancelled_clone_opens_nothing_and_another_can_start(cloning):
    window, fakes = cloning
    with prism.headless(window, timeout=20) as app:
        window.cl_open.value += 1
        window.cl_query.value = "bob/other"
        window.cl_go.value += 1
        app.wait_until(lambda: FakeClone.made and not window.cl_idle.value, 5)
        window.cl_cancel.value += 1
        app.wait_until(lambda: window.cl_message.value == "Cancelled", 5)
        assert window.cl_idle.value and window.cl_popup.open and fakes.quits == 0


def test_without_gh_an_address_can_still_be_cloned(folders, monkeypatch):
    monkeypatch.setattr("candide.ui.clone_form.Clone", FakeClone)
    FakeClone.made = []
    window = start_window(folders[0], quit=lambda: None, github=FakeGitHub("gh is not installed"))
    with prism.headless(window, timeout=20) as app:
        window.cl_open.value += 1
        app.wait_until(lambda: "gh is not installed" in window.cl_message.value, 5)
        window.cl_query.value = "alice/tool"
        window.cl_go.value += 1
        app.wait_until(lambda: FakeClone.made, 5)
    window.close()


class FakeProject:
    """A background project's door: `state` as project_calls answers it."""

    def __init__(self, folder, waiting=0, busy=False, stops=True):
        self.entry = Entry(folder, 1, "address", "00")
        self.agent = {"agent": "Fake", "busy": busy, "waiting": waiting, "auto": False, "ended": False}
        self.takes, self.error = 0.0, None  # seconds before "quit" answers, and what it answers then
        self.stops, self.stopped, self.silent = stops, False, threading.Event()

    def call(self, name, *, seconds=30.0):
        if self.silent.is_set():
            threading.Event().wait(min(seconds, 2))
            raise DoorError("the project does not answer")
        if name == "quit":
            if self.takes > seconds:
                raise DoorError("the project does not answer")
            if self.error is not None:
                self.stopped = isinstance(self.error, Gone)
                raise self.error
            self.stopped = self.stops
            return self.stops
        return {"agent": self.agent, "sessions": [{"busy": self.agent["busy"], "waiting": 1, "questions": self.agent["waiting"], "ended": False}]}

    def close(self):
        pass


@pytest.fixture
def at_work(folders, tmp_path):
    projects = [
        FakeProject(tmp_path / "asks", waiting=1, busy=True),
        FakeProject(tmp_path / "idle"),
        FakeProject(tmp_path / "works", busy=True),
    ]
    in_window = Entry(tmp_path / "in-a-window", 2)
    made = []

    def make(recent=folders[0]):
        fakes = Fakes()
        window = start_window(
            recent, choose_files=fakes.choose_files, quit=fakes.quit,
            entries=lambda: [in_window, *(each.entry for each in projects if not each.stopped)],
            client=lambda entry, seconds: next(each for each in projects if each.entry == entry),
        )
        made.append(window)
        return window, fakes

    yield make, projects
    for window in made:
        window.close()


def _at_work(window):
    return window._at_work.lines.shown()


def _stop(window, at):
    window._at_work.lines.stop_button(at).value += 1


def test_projects_at_work_are_listed(at_work):
    make, projects = at_work
    window, fakes = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: _at_work(window) == [("asks", "asks you"), ("idle", "idle"), ("works", "working")], 5)
        assert window.has_at_work.value
        projects[1].agent["busy"] = True
        app.wait_until(lambda: _at_work(window)[1] == ("idle", "working"), 10)  # looked at again
        if hasattr(app, "rect"):  # three short rows, and Recent folders keeps the room under them
            lines = [app.rect(window._at_work.lines.link(at)) for at in range(3)]
            recent = app.rect(window.recent)
            assert all(after[1] - before[1] < 60 for before, after in zip(lines, lines[1:])), lines
            assert recent[1] >= lines[-1][1] + lines[-1][3] and recent[3] > sum(line[3] for line in lines), (lines, recent)
        window._at_work.lines.link(1).value += 1
        app.wait_until(lambda: fakes.quits == 1, 5)
    assert window.chosen == projects[1].entry.folder
    if prism_has("live_tooltips"):  # each Stop names its project, read as the pointer rests
        assert {"Stop asks's agents: you are asked first", "Stop works's agents: you are asked first"} <= set(prism._tooltips(window))


def test_stopping_one_asks_then_takes_it_off_the_list(at_work):
    make, projects = at_work
    window, fakes = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: len(_at_work(window)) == 3, 5)
        _stop(window, 2)
        app.wait_until(lambda: window.stop_popup.open, 5)
        assert "works" in window.stop_text.value and not projects[2].stopped
        window.stop_go.value += 1
        app.wait_until(lambda: [name for name, _ in _at_work(window)] == ["asks", "idle"], 5)
        assert projects[2].stopped and not window.stop_popup.open and fakes.quits == 0


def test_one_that_would_lose_something_is_not_stopped_from_here(at_work):
    make, projects = at_work
    projects[1].stops = False
    window, _ = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: len(_at_work(window)) == 3, 5)
        _stop(window, 1)
        window.stop_go.value += 1
        app.wait_until(lambda: "in its window" in window.message.value, 5)
        assert len(_at_work(window)) == 3


def test_one_that_does_not_answer_does_not_hold_the_window(at_work):
    make, projects = at_work
    projects[0].silent.set()
    window, _ = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: [note for _, note in _at_work(window)] == ["not answering", "idle", "working"], 5)
        assert not window._at_work.lines.can_stop(0) and window._at_work.lines.can_stop(1)


def test_with_none_at_work_there_is_no_list(folders):
    window, _ = _window(folders[0])
    assert not window.has_at_work.value


def test_the_start_window_leads_to_the_manager(folders):
    recent, _ = folders
    window, fakes = _window(recent)
    window.several.value += 1
    assert window.wants_manager and window.chosen is None and fakes.quits == 1


def test_the_first_time_the_look_and_the_keys_are_asked(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.first_steps.setup.agents", lambda: [Check("Vibe", "", "/bin/vibe"), Check("Codex", "")])
    fakes = Fakes()
    settings = user_only()
    window = start_window(
        RecentFolders(), choose_files=fakes.choose_files, quit=fakes.quit, entries=lambda: [], settings=settings, first=is_first(),
    )
    with prism.headless(window, timeout=20) as app:
        assert window.fs_there.value and window.fs_agents.value == "Agents to talk to in a project: Vibe."
        assert (window.fs_theme.value, window.fs_keymap.value) == ("Dark", "Candide")
        window.fs_theme.value = "Light"
        window.fs_keymap.value = "VS Code"
        app.wait_until(lambda: (settings.current.theme, settings.current.keymap) == ("light", "vscode"))
    window.close()
    assert (user_only().current.theme, is_first()) == ("light", False)


def test_a_folder_opened_once_is_no_first_time(folders):
    assert is_first()
    RecentFolders().add(folders[1][0])
    assert not is_first()


def test_the_users_theme_is_the_start_windows(folders, monkeypatch):
    applied = []
    monkeypatch.setattr("candide.ui.start_window.apply_look", lambda settings, compact: applied.append(settings.theme))
    user_only().set("theme", "light")
    window, _ = _window(folders[0])
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: applied == ["light"])
        assert not window.fs_there.value
    window.close()


def test_a_busy_project_has_the_time_to_stop(at_work):
    make, projects = at_work
    projects[1].takes = 6.0
    window, _ = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: len(_at_work(window)) == 3, 5)
        _stop(window, 1)
        window.stop_go.value += 1
        app.wait_until(lambda: len(_at_work(window)) == 2, 5)
        assert window.message.value == ""


def test_stopping_a_project_is_given_the_time_it_takes_to_be_reached(folders, tmp_path):
    """A door that takes a moment to answer is not given up on after the two seconds of looking at it."""
    project = FakeProject(tmp_path / "works")

    def client(entry, seconds):
        if seconds < 10:  # as `Client`: one that does not answer in `seconds` cannot be reached
            raise DoorError("the project does not answer")
        return project

    fakes = Fakes()
    window = start_window(folders[0], choose_files=fakes.choose_files, quit=fakes.quit, entries=lambda: [project.entry], client=client)
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: _at_work(window), 5)
        _stop(window, 0)
        window.stop_go.value += 1
        app.wait_until(lambda: project.stopped, 5)
    window.close()


@pytest.mark.parametrize("error, said, left", [
    (DoorError("its window is busy, try again in a moment"), "Cannot stop idle: its window is busy, try again in a moment", 3),
    (Gone(), "", 2),
])
def test_a_project_too_busy_to_stop_says_so_and_one_that_ended_did_stop(at_work, error, said, left):
    make, projects = at_work
    projects[1].error = error
    window, _ = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: len(_at_work(window)) == 3, 5)
        _stop(window, 1)
        window.stop_go.value += 1
        app.wait_until(lambda: window.message.value == said and len(_at_work(window)) == left, 5)
