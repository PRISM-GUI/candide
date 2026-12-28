"""A merge and a rebase with conflicts, solved in the window."""

import pytest

from candide.core import notebook as nb
from candide.plugins.git_model import FileChange, GitStatus
from candide.plugins.git_ongoing import GitOngoing
from git_help import choose, commit, git, made, notebook, rows, shown

_MARKED = "<<<<<<< "


@pytest.fixture
def repo(tmp_path):
    made(tmp_path, a_txt="a\nb\nc\nd\ne\nf\ng\nh\nb2\nz\n", keep_txt="x\n")
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "fix one", a_txt="a\nfix\nc\nd\ne\nf\ng\nh\nFIX\nz\n")
    git(tmp_path, "switch", "main")
    commit(tmp_path, "main one", a_txt="a\nmain\nc\nd\ne\nf\ng\nh\nMAIN\nz\n")
    return tmp_path


def _open_conflict(window, app):
    app.wait_until(lambda: "  U a.txt" in rows(window), 10)
    window._post(lambda: window.git_rows_source.activate(rows(window).index("  U a.txt")))
    app.wait_until(lambda: "a.txt" in window._documents and window._documents["a.txt"].phantom_lines, 10)
    return window._documents["a.txt"]


def _click(window, document, tag, word):
    assert word in next(words for _at, _kind, words, a_tag in document.phantom_lines if a_tag == tag)
    window._post(lambda: window._git.conflicts._word_clicked("a.txt", tag, word))


def test_a_merge_is_solved_conflict_by_conflict_then_goes_on(repo):
    git(repo, "merge", "fix", check=False)
    with shown(repo) as (window, app):
        document = _open_conflict(window, app)
        assert window.og_there.value and window.og_text.value == "Merging fix into main"
        assert not window.og_ready.value and not window.og_can_skip.value
        assert document.phantom_lines[0][2][:3] == ["Take yours (main)", "Take theirs (fix)", "Take both"]
        app.wait_until(lambda: document.caret[0] == 1, 5)
        app.press_keys(["Alt+F5"])
        app.wait_until(lambda: document.text.split("\n")[document.caret[0]].startswith(_MARKED) and document.caret[0] > 1, 5)

        _click(window, document, 1, "Take both")
        app.wait_until(lambda: len(document.phantom_lines) == 1, 5)
        _click(window, document, 0, "Take theirs (fix)")
        app.wait_until(lambda: document.phantom_lines[0][2] == ["No conflict is left", "Mark as solved"], 5)
        assert document.text == "a\nfix\nc\nd\ne\nf\ng\nh\nMAIN\nFIX\nz\n"
        document.undo()
        app.wait_until(lambda: len(document.phantom_lines) == 1 and "Take both" in document.phantom_lines[0][2], 5)
        _click(window, document, 0, "Take yours (main)")
        app.wait_until(lambda: "Mark as solved" in document.phantom_lines[0][2], 5)
        _click(window, document, -1, "Mark as solved")
        app.wait_until(lambda: window.og_ready.value, 10)
        assert document.phantom_lines == []
        assert "Staged (1)" in rows(window)

        window.og_go.value += 1
        app.wait_until(lambda: not window.og_there.value, 10)
    assert git(repo, "show", "HEAD:a.txt") == "a\nmain\nc\nd\ne\nf\ng\nh\nMAIN\nFIX\nz\n"
    assert git(repo, "log", "-1", "--format=%s") == "Merge branch 'fix'\n"


def test_a_rebase_says_whose_is_whose_and_can_be_given_up(repo):
    git(repo, "switch", "fix")
    git(repo, "rebase", "main", check=False)
    with shown(repo) as (window, app):
        document = _open_conflict(window, app)
        assert window.git_branch.value.startswith("fix")
        assert document.phantom_lines[0][2][:2] == ["Take theirs (main)", "Take yours (fix)"]
        _click(window, document, 0, "Take yours (fix)")
        app.wait_until(lambda: "\nfix\nc" in document.text and "a.txt" in window._modified, 5)
        window.og_abort.value += 1
        app.wait_until(lambda: "Save a.txt first" in window.status.value, 5)
        window._post(window._save)
        app.wait_until(lambda: "a.txt" not in window._modified, 5)
        solved = document.text
        window.og_abort.value += 1
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert "fix goes back to where it was" in window.discard_text.value
        window.discard_yes.value += 1
        app.wait_until(lambda: not window.og_there.value, 10)
        assert (repo / "a.txt").read_text() == "a\nfix\nc\nd\ne\nf\ng\nh\nFIX\nz\n"
        kept = window.core.local_history.read(
            lambda history: [history.data(version.id)[1].decode() for version in history.versions("a.txt")]
        ).result()
        assert solved in kept


def test_a_whole_file_is_taken_from_the_menu_and_what_it_was_is_kept(repo):
    git(repo, "merge", "fix", check=False)
    marked = (repo / "a.txt").read_text()
    with shown(repo) as (window, app):
        app.wait_until(lambda: "  U a.txt" in rows(window), 10)
        choose(window, "  U a.txt", "Take theirs (fix)")
        app.wait_until(lambda: "Staged (1)" in rows(window), 10)
        assert (repo / "a.txt").read_text() == "a\nfix\nc\nd\ne\nf\ng\nh\nFIX\nz\n"
        kept = window.core.local_history.read(
            lambda history: [history.data(version.id)[1].decode() for version in history.versions("a.txt")]
        ).result()
        assert marked in kept


def test_a_file_with_markers_is_not_solved(repo):
    git(repo, "merge", "fix", check=False)
    with shown(repo) as (window, app):
        app.wait_until(lambda: "  U a.txt" in rows(window), 10)
        choose(window, "  U a.txt", "Mark as solved")
        app.wait_until(lambda: "still has conflicts" in window.status.value, 10)
        assert "  U a.txt" in rows(window)


def test_an_agent_is_told_whose_each_side_is(repo, monkeypatch):
    git(repo, "merge", "fix", check=False)
    given = []
    with shown(repo) as (window, app):
        monkeypatch.setattr(window._agents, "start_for", lambda task, *args, **more: given.append(task))
        document = _open_conflict(window, app)
        _click(window, document, 1, "Ask an agent…")
        app.wait_until(lambda: given, 10)
    (task,) = given
    assert task.title == "To solve the conflict in a.txt"
    assert "> Under way: 'Merging fix into main'\n> Above each =======: 'yours (main)'\n> Below it: 'theirs (fix)'" in task.prompt
    assert "> MAIN\n> =======\n> FIX" in task.prompt and "> main" not in task.prompt


def test_a_file_that_one_side_deleted_is_kept_or_deleted(repo):
    git(repo, "switch", "fix")
    commit(repo, "changed", keep_txt="changed\n")
    git(repo, "switch", "main")
    git(repo, "rm", "keep.txt")
    git(repo, "commit", "-m", "deleted")
    git(repo, "merge", "fix", check=False)
    with shown(repo) as (window, app):
        window.open_file("keep.txt")
        app.wait_until(lambda: "keep.txt" in window._documents and window._documents["keep.txt"].phantom_lines, 10)
        assert window._documents["keep.txt"].phantom_lines[0][2] == ["Deleted in yours (main):", "Keep the file", "Delete it"]
        window._post(lambda: window._git.conflicts._word_clicked("keep.txt", -1, "Delete it"))
        app.wait_until(lambda: not (repo / "keep.txt").exists(), 10)
        app.wait_until(lambda: "  U keep.txt" not in rows(window), 10)


def test_a_notebook_is_merged_cell_by_cell_and_opens_as_one(tmp_path):
    made(tmp_path, a_ipynb=notebook("a", "b"))
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "theirs", a_ipynb=notebook("a", "b2", ran=2))
    git(tmp_path, "switch", "main")
    commit(tmp_path, "mine", a_ipynb=notebook("a2", "b", ran=1))
    git(tmp_path, "merge", "fix", check=False)
    with shown(tmp_path) as (window, app):
        app.wait_until(lambda: "  U a.ipynb" in rows(window), 10)
        row = rows(window).index("  U a.ipynb")
        window._post(lambda: window.git_rows_source.activate(row))
        app.wait_until(lambda: "a.ipynb" in window._documents and window._documents["a.ipynb"].phantom_lines, 10)
        assert window._documents["a.ipynb"].phantom_lines[0][2] == ["A notebook:", "Merge cell by cell"]
        window._post(lambda: window._git.conflicts._word_clicked("a.ipynb", -1, "Merge cell by cell"))
        app.wait_until(lambda: window._notebooks.read_tab("a.ipynb") is not None, 10)
        assert [nb.source_of(cell) for cell in window._notebooks.read_tab("a.ipynb").book.cells] == ["a2", "b2"]
        assert window.open_files.to_list().count("a.ipynb") == 1
        window._post(lambda: window._git.conflicts._solved("a.ipynb"))
        app.wait_until(lambda: window.og_ready.value, 10)


def _with_beside(text, kernel, tags):
    book = nb.read(text.encode())
    book.set_kernel(kernel, kernel, "python")
    book.cells[0]["metadata"]["tags"] = tags
    return nb.write(book).decode()


def test_a_notebook_says_what_both_sides_changed_beside_its_text(tmp_path):
    made(tmp_path, a_ipynb=_with_beside(notebook("a", "b"), "python3", []))
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "theirs", a_ipynb=_with_beside(notebook("a", "b2"), "lab", ["slow"]))
    git(tmp_path, "switch", "main")
    commit(tmp_path, "mine", a_ipynb=_with_beside(notebook("a2", "b"), "own", ["fast"]))
    git(tmp_path, "merge", "fix", check=False)
    with shown(tmp_path) as (window, app):
        app.wait_until(lambda: "  U a.ipynb" in rows(window), 10)
        window._post(lambda: window._git.conflicts._merge_cells("a.ipynb"))
        app.wait_until(lambda: window._notebooks.read_tab("a.ipynb") is not None, 10)
        tab = window._notebooks.read_tab("a.ipynb")
        app.wait_until(lambda: tab.note_there.value, 10)
        assert tab.note.value.startswith("Both sides changed the kernel: own was kept (") and "not lab (" in tab.note.value
        first, second = tab.in_order()
        assert "both sides changed the tags: fast was kept" in first.said.value and "both sides" not in second.said.value
        tab.other_side.value += 1
        app.wait_until(lambda: "lab was kept (" in tab.note.value and "slow was kept (" in first.said.value, 10)
        assert (tab.book.kernel_name, tab.book.cells[0]["metadata"]["tags"]) == ("lab", ["slow"]) and [nb.source_of(cell) for cell in tab.book.cells] == ["a2", "b2"]
        tab.other_side.value += 1
        app.wait_until(lambda: "own was kept (" in tab.note.value and "fast was kept (" in first.said.value, 10)
        window._post(lambda: window._git.conflicts._solved("a.ipynb"))
        app.wait_until(lambda: not tab.note_there.value and not tab.may_take.value and "both sides" not in first.said.value, 10)


def test_a_notebook_that_cannot_be_read_beside_its_cells_says_so(tmp_path, monkeypatch):
    made(tmp_path, a_ipynb=_with_beside(notebook("a", "b"), "python3", []))
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "theirs", a_ipynb=_with_beside(notebook("a", "b2"), "lab", ["slow"]))
    git(tmp_path, "switch", "main")
    commit(tmp_path, "mine", a_ipynb=_with_beside(notebook("a2", "b"), "own", ["fast"]))
    git(tmp_path, "merge", "fix", check=False)

    def fails(ongoing, path):
        raise OSError("the object is gone")

    monkeypatch.setattr(GitOngoing, "kept_beside_cells", fails)
    with shown(tmp_path) as (window, app):
        app.wait_until(lambda: window.status.value == "Cannot read a.ipynb: the object is gone", 10)


def test_an_agent_is_asked_about_one_cell_of_a_notebook(tmp_path, monkeypatch):
    made(tmp_path, a_ipynb=notebook("a", "b = 1"))
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "theirs", a_ipynb=notebook("a", "b = 3"))
    git(tmp_path, "switch", "main")
    commit(tmp_path, "mine", a_ipynb=notebook("a", "b = 2"))
    git(tmp_path, "merge", "fix", check=False)
    given = []
    with shown(tmp_path) as (window, app):
        monkeypatch.setattr(window._agents, "start_for", lambda task, *args, **more: given.append(task))
        app.wait_until(lambda: "  U a.ipynb" in rows(window), 10)
        window._post(lambda: window._git.conflicts._merge_cells("a.ipynb"))
        app.wait_until(lambda: (tab := window._notebooks.read_tab("a.ipynb")) is not None and len(tab.views) == 2, 10)
        tab = window._notebooks.read_tab("a.ipynb")
        view = tab.views[id(tab.book.cells[1])]
        app.wait_until(lambda: view.code.phantom_lines, 10)
        assert view.code.phantom_lines[0][2] == ["Take yours (main)", "Take theirs (fix)", "Take both", "Ask an agent…"]
        window._post(lambda: view._take_side(0, "Ask an agent…"))
        app.wait_until(lambda: given, 10)
        window._post(lambda: view.code.set_text(view.code.text + "\n# more"))
        app.wait_until(lambda: "a.ipynb" in window._modified, 10)
        window._post(lambda: view._take_side(0, "Ask an agent…"))
        app.wait_until(lambda: "Save a.ipynb first" in window.status.value, 10)
    (task,) = given
    assert task.title == "To solve the conflict in cell 2 of a.ipynb"
    assert "> b = 2\n> =======\n> b = 3" in task.prompt and "> Its id: 'c1'" in task.prompt


def test_the_words_above_a_cell_s_conflict_follow_git(tmp_path, monkeypatch):
    """The notebook was open before git was read, and an agent is asked only while the file is in conflict."""
    text = notebook("<<<<<<< a\n1\n=======\n2\n>>>>>>> b")
    made(tmp_path, a_ipynb=text)
    with shown(tmp_path) as (window, app):
        window.open_file("a.ipynb")
        app.wait_until(lambda: (tab := window._notebooks.read_tab("a.ipynb")) is not None and tab.views, 10)
        (view,) = window._notebooks.read_tab("a.ipynb").views.values()
        app.wait_until(lambda: view.code.phantom_lines, 10)
        assert "Ask an agent…" not in view.code.phantom_lines[0][2]
        now = window._git.conflicts.now
        monkeypatch.setattr(window._git.conflicts, "now", lambda *_read: None)  # what git really says comes no more
        conflicted = GitStatus("main", "", 0, 0, [FileChange("a.ipynb", "U", "U", "conflicted")])
        window._post(lambda: now(None, conflicted))
        app.wait_until(lambda: "Ask an agent…" in view.code.phantom_lines[0][2], 10)
