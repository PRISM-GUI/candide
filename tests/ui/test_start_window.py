"""`candide` with no folder: the start window offers Open Folder… and the recent folders; the
dialog and the end of the run are fakes."""

import pathlib
import threading

import prism
import pytest

from candide.core.recent import RecentFolders
from candide.plugins.clone import CloneError
from candide.plugins.github_model import RemoteRepository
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


def _window(recent):
    fakes = Fakes()
    return start_window(recent, choose_files=fakes.choose_files, quit=fakes.quit), fakes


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


def test_with_no_recent_folder_it_says_so(tmp_path):
    window, _ = _window(RecentFolders(tmp_path / "none.json"))
    assert not window.has_recent.value
    assert window.message.value == "No recent folders yet"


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
