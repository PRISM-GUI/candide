"""`candide` with no folder: the start window offers Open Folder… and the recent folders; the
dialog and the end of the run are fakes."""

import pathlib

import prism
import pytest

from candide.core.recent import RecentFolders
from candide.ui.start_window import StartWindow, shown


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
    return StartWindow(recent, choose_files=fakes.choose_files, quit=fakes.quit), fakes


def test_the_recent_folders_are_listed_newest_first(folders):
    recent, (one, two) = folders
    window, _ = _window(recent)
    assert window.recent.to_list() == [shown(two), shown(one)]


def test_a_folder_under_home_shows_with_a_tilde(monkeypatch, tmp_path):
    monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path)
    assert shown(tmp_path / "code" / "x") == "~/code/x"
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
    assert window.recent.to_list() == []
    assert window.message.value == "No recent folders yet"
