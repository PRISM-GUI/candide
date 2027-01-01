"""One change of a file, or some of its lines, staged, unstaged and discarded in the file's diff tab."""

import pytest

from git_help import choose, git, made, notebook, rows, shown, write

_BEFORE = "".join(f"line {n}\n" for n in range(30))
_AFTER = _BEFORE.replace("line 2\n", "LINE 2\nmore\n").replace("line 25\n", "")


@pytest.fixture
def repo(tmp_path):
    made(tmp_path, a_txt=_BEFORE)
    write(tmp_path, a_txt=_AFTER)
    return tmp_path


def _diff(window, app, staged=False):
    key = "diff:staged:a.txt" if staged else "diff:a.txt"
    window._post(lambda: window._git._open_diff(("file", "a.txt", staged)))
    app.wait_until(lambda: window.current_file.value == key and window._git.diffs[key].phantom_lines, 10)
    return window._git.diffs[key]


def _staged(repo):
    return git(repo, "show", ":a.txt")


def _on_line(document, text):
    return document.text.split("\n").index(text)


def test_the_words_above_a_change_stage_it_and_the_tab_follows(repo):
    with shown(repo) as (window, app):
        document = _diff(window, app)
        assert [words for _at, _kind, words, _tag in document.phantom_lines] == [["Stage", "Discard"]] * 2
        window._post(lambda: window._git.parts._word_clicked("diff:a.txt", 1, "Stage"))
        app.wait_until(lambda: len(document.phantom_lines) == 1, 10)
        assert _staged(repo) == _BEFORE.replace("line 25\n", "")
        assert "Staged the change at line" in window.status.value
        assert (repo / "a.txt").read_text() == _AFTER


def test_a_key_stages_the_selected_lines_then_unstages_them(repo):
    with shown(repo) as (window, app):
        document = _diff(window, app)
        line = _on_line(document, "+more")
        document.focus()
        document.set_caret(line, 0)
        document.set_caret(line, 5, extend=True)
        app.wait_until(lambda: document.selection == ((line, 0), (line, 5)), 5)
        app.press_keys(["Ctrl+Alt+A"])
        app.wait_until(lambda: "Staged (1)" in rows(window), 10)
        assert _staged(repo) == _BEFORE.replace("line 2\n", "line 2\nmore\n")

        staged = _diff(window, app, staged=True)
        assert [words for _at, _kind, words, _tag in staged.phantom_lines] == [["Unstage"]]
        window._post(lambda: window._run_command("window.stage_lines"))
        app.wait_until(lambda: "diff:staged:a.txt" not in window.open_files.to_list(), 10)  # nothing is left in it
        assert _staged(repo) == _BEFORE


def _now(repo) -> str:
    """The file; nothing while git replaces it, which removes it first."""
    try:
        return (repo / "a.txt").read_text()
    except FileNotFoundError:
        return ""


def test_the_right_click_says_what_it_would_do_and_does_it(repo):
    with shown(repo) as (window, app):
        document = _diff(window, app)
        line = _on_line(document, "-line 2")
        document.set_caret(line, 0)
        app.wait_until(lambda: document.caret == (line, 0), 5)
        assert window._git.parts._items() == ["Stage the change at line 3", "Discard the change at line 3", "-", "Copy"]
        document.set_caret(line + 2, 1, extend=True)
        app.wait_until(lambda: document.selection[1] == (line + 2, 1), 5)
        items = window._git.parts._items()
        assert items[:2] == ["Stage the 3 selected lines", "Discard the 3 selected lines"]
        window._post(lambda: window._git.parts._chosen(items[1]))
        app.wait_until(lambda: _now(repo) == _BEFORE.replace("line 25\n", ""), 10)
        assert not window.discard_popup.open


def test_what_is_discarded_is_in_the_local_history(repo):
    with shown(repo) as (window, app):
        _diff(window, app)
        window._post(lambda: window._git.parts._word_clicked("diff:a.txt", 0, "Discard"))
        app.wait_until(lambda: _now(repo) not in ("", _AFTER), 10)
        kept = window.core.local_history.read(
            lambda history: [history.data(version.id)[1].decode() for version in history.versions("a.txt")]
        ).result()
        assert _AFTER in kept
        app.wait_until(lambda: "is in its history" in window.status.value, 5)


def test_a_file_the_history_does_not_keep_is_asked_about_first(repo):
    big = "x" * 1_200_000 + "\n"
    write(repo, a_txt=_AFTER + big)
    with shown(repo) as (window, app):
        _diff(window, app)
        window._post(lambda: window._git.parts._word_clicked("diff:a.txt", 0, "Discard"))
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert "cannot be undone" in window.discard_text.value
        assert (repo / "a.txt").read_text() == _AFTER + big


def test_a_file_with_edits_not_saved_is_not_changed_under_them(repo):
    with shown(repo) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: "a.txt" in window._documents, 10)
        window._documents["a.txt"].set_text("mine\n")
        app.wait_until(lambda: "a.txt" in window._modified, 10)
        _diff(window, app)
        window._post(lambda: window._git.parts._word_clicked("diff:a.txt", 0, "Discard"))
        app.wait_until(lambda: "Save a.txt first" in window.status.value, 10)
        assert (repo / "a.txt").read_text() == _AFTER


def test_the_next_change_of_a_diff(repo):
    with shown(repo) as (window, app):
        document = _diff(window, app)
        first, second = window._git.parts._shown[window.current_file.value].stops
        assert document.caret[0] == first  # a diff opens at its first change
        document.focus()
        for key, place in (("Alt+F5", second), ("Shift+Alt+F5", first)):
            app.press_keys([key])
            app.wait_until(lambda: document.caret[0] == place, 5)


def test_discarding_a_new_folder_keeps_its_files_in_the_local_history(repo):
    (repo / "new").mkdir()
    (repo / "new" / "b.txt").write_text("bee\n")
    with shown(repo) as (window, app):
        app.wait_until(lambda: "  ? new" in rows(window), 10)
        choose(window, "  ? new", "Discard changes")
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert "stays in its history" in window.discard_text.value
        window.discard_yes.value += 1
        app.wait_until(lambda: not (repo / "new").exists(), 10)
        gone = lambda: window.core.local_history.read(lambda history: [version.path for version in history.gone()]).result()
        app.wait_until(lambda: gone() == ["new/b.txt"], 10)


def test_one_cell_of_a_notebook_is_staged_and_the_tab_follows(tmp_path):
    made(tmp_path, n_ipynb=notebook("a", "b", "c"))
    write(tmp_path, n_ipynb=notebook("a2", "b", "c2"))
    with shown(tmp_path) as (window, app):
        window._post(lambda: window._git._open_diff(("file", "n.ipynb", False)))
        app.wait_until(lambda: "diff:n.ipynb" in window._git.diffs and window._git.diffs["diff:n.ipynb"].phantom_lines, 10)
        document = window._git.diffs["diff:n.ipynb"]
        assert document.text == "@@ Cell 1 @@\n-a\n+a2\n@@ Cell 3 @@\n-c\n+c2\n"
        assert [(line, words) for line, _kind, words, _tag in document.phantom_lines] == [(0, ["Stage", "Discard"]), (3, ["Stage", "Discard"])]
        document.set_caret(4, 0)
        app.wait_until(lambda: document.caret == (4, 0), 5)
        assert window._git.parts._items() == ["Stage cell 3", "Discard cell 3", "-", "Copy"]
        window._post(lambda: window._git.parts._chosen("Stage cell 3"))
        app.wait_until(lambda: len(document.phantom_lines) == 1, 10)
        assert git(tmp_path, "show", ":n.ipynb") == notebook("a", "b", "c2") and window.status.value == "Staged cell 3 of n.ipynb"
        window._post(lambda: window._git.parts._word_clicked("diff:n.ipynb", 0, "Discard"))
        app.wait_until(lambda: "diff:n.ipynb" not in window.open_files.to_list(), 10)
        assert (tmp_path / "n.ipynb").read_text() == notebook("a", "b", "c2")
        window._post(lambda: window._git._open_diff(("file", "n.ipynb", True)))
        app.wait_until(lambda: "diff:staged:n.ipynb" in window._git.diffs and window._git.diffs["diff:staged:n.ipynb"].phantom_lines, 10)
        window._post(lambda: window._run_command("window.stage_lines"))
        app.wait_until(lambda: git(tmp_path, "show", ":n.ipynb") == notebook("a", "b", "c"), 10)


def test_a_new_notebook_shows_its_cells_and_goes_as_a_whole(tmp_path):
    made(tmp_path, a_txt="a\n")
    write(tmp_path, n_ipynb=notebook("x = 1"))
    with shown(tmp_path) as (window, app):
        window._post(lambda: window._git._open_diff(("file", "n.ipynb", False)))
        app.wait_until(lambda: "diff:n.ipynb" in window._git.diffs and "+x = 1" in window._git.diffs["diff:n.ipynb"].text, 10)
        assert window._git.diffs["diff:n.ipynb"].phantom_lines == [] and window._git.parts._items() == ["Copy"]
