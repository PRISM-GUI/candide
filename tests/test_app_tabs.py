"""Several open files at once: saved together, closed together, and one opened again."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.build_system import names
from candide.ui.menus import said
from candide.ui.tabs import reads_files
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)
NAMES = ("a.txt", "b.txt", "src/c.txt")


@pytest.fixture
def window(tmp_path):
    (tmp_path / "src").mkdir()
    for name in NAMES:
        (tmp_path / name).write_text("one\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _open_all(window, app, edited=()):
    _on_logic_thread(window, app, lambda: [window._open(name) for name in NAMES])
    for name in edited:
        _on_logic_thread(window, app, lambda: window._documents[name].replace((0, 0), (0, 0), "new "))
    app.wait_until(lambda: window._modified == set(edited), 5)


def _read(window, name):
    return (window.core.workspace.root / name).read_text()


def test_save_all_saves_each_file_a_closed_one_too(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("a.txt", "b.txt"))
        _on_logic_thread(window, app, lambda: window.open_files.erase(0))
        app.press_keys(["Ctrl+Alt+S"])
        app.wait_until(lambda: not window._modified and window.status.value == "Saved 2 files", 5)
    assert [_read(window, name) for name in NAMES] == ["new one\n", "new one\n", "one\n"]


def test_a_file_that_cannot_be_saved_is_said_and_stays_unsaved(window, monkeypatch):
    def refuse(_path, _text):
        raise OSError(28, "disk full")

    monkeypatch.setattr("candide.app.save_text", refuse)
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("a.txt",))
        _on_logic_thread(window, app, window._tabs.save_all)
        assert window.status.value == "cannot save a.txt: disk full" and window._modified == {"a.txt"}


def test_ctrl_w_closes_the_shown_tab_and_ctrl_shift_t_opens_it_again(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app)
        app.wait_until(lambda: window.current_file.value == "src/c.txt", 5)
        app.press_keys(["Ctrl+W"])
        app.wait_until(lambda: window.open_files.to_list() == ["a.txt", "b.txt"], 5)
        app.press_keys(["Ctrl+W"])
        app.wait_until(lambda: len(window.open_files.to_list()) == 1, 5)
        app.press_keys(["Ctrl+Shift+T"])
        app.press_keys(["Ctrl+Shift+T"])
        app.wait_until(lambda: sorted(window.open_files.to_list()) == sorted(NAMES), 5)
        assert window.current_path == "src/c.txt"
        _on_logic_thread(window, app, window._tabs.reopen)
        assert window.status.value == "No closed tab to open again"


def test_a_deleted_file_is_not_opened_again(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app)
        _on_logic_thread(window, app, window._tabs.close_all)
        app.wait_until(lambda: window.open_files.to_list() == [], 5)
        (window.core.workspace.root / "src" / "c.txt").unlink()
        _on_logic_thread(window, app, window._tabs.reopen)
        assert window.current_path in ("a.txt", "b.txt")


def test_close_all_closes_at_once_when_all_is_saved(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app)
        _on_logic_thread(window, app, lambda: window._tab_menu_chosen("a.txt", "Close all"))
        app.wait_until(lambda: window.open_files.to_list() == [], 5)
        assert not window.ct_popup.open


def test_close_all_asks_about_unsaved_edits(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("b.txt",))
        _on_logic_thread(window, app, window._tabs.close_all)
        assert window.ct_popup.open and window.ct_text.value == "Not saved:\nb.txt"
        assert len(window.open_files.to_list()) == 3 and _read(window, "b.txt") == "one\n"
        _on_logic_thread(window, app, window._tabs._save_and_close)
        app.wait_until(lambda: window.open_files.to_list() == [], 5)
        assert _read(window, "b.txt") == "new one\n"


def test_what_is_closed_without_saving_is_the_files_again(window):
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("b.txt",))
        _on_logic_thread(window, app, window._tabs.close_all)
        _on_logic_thread(window, app, window._tabs._discard_and_close)
        app.wait_until(lambda: window.open_files.to_list() == [] and not window._modified, 5)
        _on_logic_thread(window, app, lambda: window._open("b.txt"))
        assert _read(window, "b.txt") == window._documents["b.txt"].text == "one\n"


def test_a_new_file_from_the_menu_is_beside_the_one_shown(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("src/c.txt"))
        app.press_keys(["Ctrl+N"])
        app.wait_until(lambda: window.file_name_popup.open, 5)
        assert window.file_name_title.value == "New file in src"
        _on_logic_thread(window, app, lambda: window._files.name_submitted("deep/d.txt"))
        app.wait_until(lambda: window.current_path == "src/deep/d.txt", 5)
        _on_logic_thread(window, app, lambda: (window._files.new_file(), window._files.name_submitted("../../../x.txt")))
        assert "not a place in the project" in window.status.value


def test_the_status_bar_counts_the_files_not_saved_and_saves_them(window):
    with prism.headless(window, timeout=20) as app:
        assert not window.has_unsaved.value
        _open_all(window, app, edited=("a.txt", "b.txt"))
        app.wait_until(lambda: window.has_unsaved.value and window.unsaved.text == "2 files not saved", 5)
        _on_logic_thread(window, app, lambda: setattr(window.unsaved, "value", window.unsaved.value + 1))
        app.wait_until(lambda: not window.has_unsaved.value and not window._modified, 5)
    assert _read(window, "a.txt") == "new one\n"


def test_what_runs_the_files_saves_them_first(window, monkeypatch):
    seen = []
    monkeypatch.setattr(window.core.commands, "run", lambda _name, path: seen.append(_read(window, path)))
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("a.txt", "b.txt"))
        (window.core.workspace.root / "b.txt").unlink()  # deleted while it is edited: it does not come back
        _on_logic_thread(window, app, lambda: window._run_command("run.file", path="a.txt"))
        app.wait_until(lambda: seen == ["new one\n"], 5)
        assert window._modified == {"b.txt"} and not (window.core.workspace.root / "b.txt").exists()


def test_nothing_runs_with_a_file_that_cannot_be_saved(window, monkeypatch):
    def refuse(_path, _text):
        raise OSError(28, "disk full")

    ran = []
    monkeypatch.setattr(window.core.commands, "run", lambda _name, path: ran.append(path))
    monkeypatch.setattr("candide.app.save_text", refuse)
    with prism.headless(window, timeout=20) as app:
        _open_all(window, app, edited=("a.txt",))
        _on_logic_thread(window, app, lambda: window._run_command("run.file", path="a.txt"))
        app.wait_until(lambda: window.status.value == "Run File failed: cannot save a.txt: disk full", 5)
    assert not ran


@pytest.mark.parametrize(
    ("command", "reads"),
    [("meson.build", True), ("cmake.test", True), ("mcu.load", True), ("arduino.load", True), ("arduino.use_board", False), ("debug.test", True), ("run.find_errors", True), ("run.find_test_errors", True), ("meson.cancel", False), ("debug.continue", False), ("window.stop", False)],
)
def test_which_commands_read_the_files(command, reads):
    assert reads_files(command) is reads


@pytest.mark.parametrize("system", names())
def test_every_build_reads_the_files_and_is_said_in_plain_words(system):
    assert reads_files(f"{system}.build") and said(f"{system}.build") == "Build"
