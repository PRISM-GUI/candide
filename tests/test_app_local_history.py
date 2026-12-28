"""What a file was before, for the user: its list, its change against now, and taking it back."""

import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.kept_rows import TAKE_BACK
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(90)


@pytest.fixture
def opened():
    windows = []

    def open_it(root):
        windows.append(build_window(open_workspace(root)))
        return windows[-1]

    yield open_it
    for window in windows:
        window.close()


@pytest.fixture
def plain(tmp_path, opened):
    (tmp_path / "src").mkdir()
    for path in ("a.txt", "src/b.txt", "src/c.txt"):
        (tmp_path / path).write_text(f"{path}\n")
    return opened(tmp_path)


@pytest.fixture
def repository(tmp_path, opened):
    (tmp_path / "a.txt").write_text("a.txt\n")
    for args in (["init", "-b", "main"], ["add", "."], ["commit", "-m", "first"]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True, capture_output=True)
    Trust().trust(tmp_path)
    return opened(tmp_path)


def _save(window, app, path, text):
    _on_logic_thread(window, app, lambda: window._open(path))
    _on_logic_thread(window, app, lambda: window._changing.replace_text(path, text))
    app.wait_until(lambda: path in window._modified, 5)
    _on_logic_thread(window, app, window._save)


def _rows(window):
    return window.quick_results.to_list()


def _choose(window, app, words):
    row = next(i for i, label in enumerate(_rows(window)) if words in label)
    _on_logic_thread(window, app, lambda: window._quick.open_row(row))


def test_without_git_a_file_lists_what_it_was_and_takes_it_back(plain, tmp_path):
    with prism.headless(plain, timeout=40) as app:
        _save(plain, app, "a.txt", "mine\n")
        _on_logic_thread(plain, app, lambda: plain._show_history("a.txt"))
        app.wait_until(lambda: plain.quick_open.open and len(_rows(plain)) == 2, 5)
        assert "Saved, you" in _rows(plain)[0] and "As it was before" in _rows(plain)[1]
        _choose(plain, app, "As it was before")
        app.wait_until(lambda: plain.current_file.value.startswith("diff:"), 5)
        tab = plain.current_file.value
        assert "-a.txt\n+mine\n" in plain._git.diffs[tab].text
        assert plain._tab_menu(tab)[0] == TAKE_BACK
        _on_logic_thread(plain, app, lambda: plain._tab_menu_chosen(tab, TAKE_BACK))
        app.wait_until(lambda: plain._documents["a.txt"].text == "a.txt\n", 5)
        app.wait_until(lambda: plain.current_path == "a.txt" and "undo goes back" in plain.status.value, 5)
        assert (tmp_path / "a.txt").read_text() == "mine\n" and "a.txt" in plain._modified  # the user saves it, or not
        _on_logic_thread(plain, app, plain._documents["a.txt"].undo)
        app.wait_until(lambda: plain._documents["a.txt"].text == "mine\n", 5)


def test_a_deleted_file_comes_back(plain, tmp_path):
    with prism.headless(plain, timeout=40) as app:
        app.wait_until(lambda: plain._kept._keeper.read(lambda history: len(history.there())).result() == 3, 5)
        (tmp_path / "a.txt").unlink()
        app.wait_until(lambda: plain._kept._keeper.read(lambda history: history.gone()).result(), 10)
        _on_logic_thread(plain, app, lambda: plain._menu_chosen("Deleted Files\u2026"))
        app.wait_until(lambda: plain.quick_open.open and _rows(plain), 5)
        _choose(plain, app, "a.txt")
        app.wait_until(lambda: plain.current_path == "a.txt", 5)
        assert (tmp_path / "a.txt").read_text() == "a.txt\n"
        app.wait_until(lambda: plain.status.value == "a.txt is back", 5)  # also once it is the current file


def test_a_deleted_folder_comes_back_at_once_and_over_nothing(plain, tmp_path):
    with prism.headless(plain, timeout=40) as app:
        app.wait_until(lambda: plain._kept._keeper.read(lambda history: len(history.there())).result() == 3, 5)
        _on_logic_thread(plain, app, lambda: (setattr(plain._files, "_delete_path", "src"), plain._files._delete_confirmed()))
        app.wait_until(lambda: len(plain._kept._keeper.read(lambda history: history.gone()).result()) == 2, 10)
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "c.txt").write_text("new\n")
        _on_logic_thread(plain, app, plain._kept.show_deleted)
        app.wait_until(lambda: plain.quick_open.open and _rows(plain), 5)
        assert _rows(plain)[0].startswith("All 2 files deleted")
        _choose(plain, app, "All 2 files")
        app.wait_until(lambda: (tmp_path / "src" / "b.txt").exists(), 5)
        app.wait_until(lambda: plain.status.value == "1 files are back; 1 could not be written", 5)
        assert (tmp_path / "src" / "c.txt").read_text() == "new\n"


def test_a_repositorys_history_has_the_kept_versions_among_the_commits(repository, tmp_path):
    with prism.headless(repository, timeout=40) as app:
        _save(repository, app, "a.txt", "mine\n")
        app.wait_until(lambda: repository._git.log._log is not None, 10)
        _on_logic_thread(repository, app, lambda: repository._show_history("a.txt"))
        table = repository.log_table
        app.wait_until(lambda: len(table.commits) == 3, 10)
        assert [table.cell_text(row, 0) for row in (0, 1)] == ["Saved", "As it was before"] and table.cell_text(2, 0) == "first"
        assert table.cell_text(0, 2) == "you" and table.cell_text(0, 3) == "" and table.cell_text(2, 3)
        _on_logic_thread(repository, app, lambda: repository._git.log._selected([1]))
        assert repository._git.log._menu() == ["Open diff", TAKE_BACK]
        _on_logic_thread(repository, app, lambda: repository._git.log._choose("Open diff"))
        app.wait_until(lambda: repository.current_file.value.startswith("diff:"), 5)
        assert "-a.txt\n+mine\n" in repository._git.diffs[repository.current_file.value].text
        _on_logic_thread(repository, app, lambda: repository._git.log._choose(TAKE_BACK))
        app.wait_until(lambda: repository._documents["a.txt"].text == "a.txt\n", 5)
        _save(repository, app, "a.txt", "again\n")
        app.wait_until(lambda: table.cell_text(0, 0) == "Saved" and len(table.commits) >= 3, 10)
        _on_logic_thread(repository, app, lambda: repository._git.log.show(""))
        app.wait_until(lambda: [commit.subject for commit in table.commits] == ["first"], 10)  # the project's has commits only


def test_a_renamed_file_keeps_its_past(plain, tmp_path):
    with prism.headless(plain, timeout=40) as app:
        _save(plain, app, "a.txt", "mine\n")
        (tmp_path / "a.txt").rename(tmp_path / "z.txt")
        _on_logic_thread(plain, app, lambda: plain._moves.follow("a.txt", "z.txt"))
        app.wait_until(lambda: len(plain._kept._keeper.read(lambda history: history.versions("z.txt")).result()) == 2, 5)


def _notebook(*sources):
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, "code", source) for source in sources]
    return nb.write(book)


@pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
def test_a_notebook_saved_is_kept_and_taken_back(tmp_path, opened, monkeypatch):
    monkeypatch.setattr("candide.core.local_history._SETTLES", 0)  # else saves so close are one
    file = tmp_path / "n.ipynb"
    before = _notebook("a = 1")
    file.write_bytes(before)
    window = opened(tmp_path)
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._open("n.ipynb"))
        app.wait_until(lambda: window._notebooks._tabs["n.ipynb"].book is not None, 10)
        tab = window._notebooks._tabs["n.ipynb"]
        _on_logic_thread(window, app, lambda: window._notebooks.act("Insert Cell Below"))
        app.wait_until(lambda: len(tab.book.cells) == 2 and "n.ipynb" in window._modified, 5)
        versions = lambda: window.core.local_history.read(lambda history: history.versions("n.ipynb")).result(5)
        first = versions()[-1]
        _on_logic_thread(window, app, lambda: window._kept.take_back(first))
        app.wait_until(lambda: window.status.value.startswith("Save n.ipynb first"), 5)
        _on_logic_thread(window, app, window._save)
        app.wait_until(lambda: [version.by for version in versions()] == ["you", ""], 5)
        _on_logic_thread(window, app, lambda: window._kept.take_back(first))
        app.wait_until(lambda: file.read_bytes() == before and len(tab.book.cells) == 1, 10)
        assert len(versions()) == 3


def test_what_the_window_wrote_is_undone_apart_from_what_was_typed(plain):
    with prism.headless(plain, timeout=40) as app:
        _on_logic_thread(plain, app, lambda: plain._open("a.txt"))
        document = plain._documents["a.txt"]
        document.focus()
        document.set_caret(0, 0)
        app.type_text("x")
        app.wait_until(lambda: document.text == "xa.txt\n", 5)
        _on_logic_thread(plain, app, lambda: plain._changing.replace_text("a.txt", "formatted\n"))
        app.wait_until(lambda: document.text == "formatted\n", 5)
        assert document.undo() and document.text == "xa.txt\n"
        assert document.undo() and document.text == "a.txt\n"
