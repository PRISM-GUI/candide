"""Edits that were not saved come back after Candide is killed."""

import json

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.core import open_workspace
from candide.core.unsaved_texts import UnsavedTexts, digest_of
from candide.ui import kept_edits


@pytest.fixture(autouse=True)
def _often(monkeypatch):
    monkeypatch.setattr(kept_edits, "_EVERY", 0.05)
    monkeypatch.setattr(kept_edits, "_OPENED_AFTER", 0.0)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("b = 1\n", encoding="utf-8")
    book = nb.empty()
    nb.set_source(book.cells[0], "x = 1")
    (tmp_path / "n.ipynb").write_bytes(nb.write(book))
    return tmp_path


class Run:
    """The window; `kill` ends it as a crash does: nothing it does while closing reaches the disk."""

    def __init__(self, project, *files):
        self.project = project
        self.window = build_window(open_workspace(project), None)
        self.files = files

    def __enter__(self):
        self._running = prism.headless(self.window, timeout=20)
        self.app = self._running.__enter__()
        for path in self.files:
            self.do(lambda path=path: self.window._open(path))
            self.until(lambda path=path: path in self.window._documents or self.window._notebooks.read_tab(path) is not None)
        return self

    def __exit__(self, *error):
        try:
            self._running.__exit__(*error)
        finally:
            self.window.close()

    def do(self, call):
        self.window._post(call)

    def until(self, true):
        self.app.wait_until(true, 10)

    def kill(self):
        self.window._kept_edits._stopped.set()
        self.window._kept_edits._thread.join()
        self.window._kept_edits.stop = self.window._kept_layout.save_layout = lambda: None

    def kept(self):
        return {each.path: each.data for each in UnsavedTexts(self.project).all()}

    def edit(self, path, text):
        self.do(lambda: self.window._documents[path].set_text(text))
        self.until(lambda: self.kept().get(path) == text.encode())


def test_edits_and_tabs_are_back_after_a_crash_and_one_undo_takes_them_away(project):
    with Run(project, "b.py", "a.py") as run:
        run.edit("a.py", "one = 1\ntwo = 'é'\n")
        run.until(lambda: "a.py" in json.dumps(run.window._kept_edits._layout))
        run.kill()
    with Run(project) as run:
        window = run.window
        run.until(lambda: "a.py" in window._modified and "b.py" in window._documents)
        assert window.current_text == "one = 1\ntwo = 'é'\n" and window.current_path == "a.py"
        assert "a.py" in window.of_text.value and "are back" in window.of_text.value and window.of_there.value
        assert (project / "a.py").read_text() == "one = 1\n"
        assert window._documents["a.py"].undo() and window.current_text == "one = 1\n"
        assert window._documents["a.py"].redo()
        window.of_yes.value += 1
        run.until(lambda: not window._modified and not run.kept())
        assert (project / "a.py").read_text(encoding="utf-8") == "one = 1\ntwo = 'é'\n"
    with Run(project) as run:
        run.until(lambda: "a.py" in run.window._documents)
        assert not run.window._modified and not run.window.of_there.value


def test_saving_or_quitting_without_leaves_nothing(project):
    with Run(project, "a.py", "b.py") as run:
        run.edit("a.py", "two\n")
        run.do(lambda: run.window._save_file("a.py"))
        run.until(lambda: not run.kept())
        run.edit("a.py", "three\n")
        run.edit("b.py", "four\n")
        assert {each.path: each.base for each in UnsavedTexts(project).all()}["a.py"] == digest_of(project / "a.py")
        run.window._kept_edits.drop()
    assert not UnsavedTexts(project).all() and (project / "a.py").read_text() == "two\n"


def test_what_was_typed_last_is_kept_when_the_window_ends_without_asking(project, monkeypatch):
    with Run(project, "a.py") as run:
        monkeypatch.setattr(kept_edits, "_EVERY", 60)
        run.do(lambda: run.window._documents["a.py"].set_text("last\n"))
        run.until(lambda: run.window.modified)
    assert [each.data for each in UnsavedTexts(project).all()] == [b"last\n"]


@pytest.mark.parametrize("gone", [False, True])
@pytest.mark.parametrize("wanted", [False, True])
def test_a_file_that_changed_since_is_asked_about(project, wanted, gone):
    with Run(project, "a.py") as run:
        run.edit("a.py", "mine\n")
        run.kill()
    (project / "a.py").unlink() if gone else (project / "a.py").write_text("theirs\n")
    with Run(project) as run:
        window = run.window
        run.until(lambda: window.of_there.value)
        assert "changed since" in window.of_text.value and not window._modified
        (window.of_yes if wanted else window.of_no).value += 1
        run.until(lambda: not window.of_there.value)
        if wanted:
            run.until(lambda: "a.py" in window._documents and window._documents["a.py"].text == "mine\n")
        else:
            run.until(lambda: not run.kept())
            assert (project / "a.py").exists() != gone
        if not gone:
            assert (project / "a.py").read_text() == "theirs\n"


def test_a_notebook_comes_back_with_its_edits(project):
    with Run(project, "n.ipynb") as run:
        tab = run.window._notebooks.read_tab("n.ipynb")
        run.do(lambda: tab.view.code.set_text("x = 2"))
        run.until(lambda: b"x = 2" in run.kept().get("n.ipynb", b""))
        run.kill()
    with Run(project) as run:
        run.until(lambda: "n.ipynb" in run.window._modified)
        tab = run.window._notebooks.read_tab("n.ipynb")
        assert [nb.source_of(cell) for cell in tab.book.cells] == ["x = 2"]
        run.window._save_file("n.ipynb")
        run.until(lambda: not run.kept())
    assert b"x = 2" in (project / "n.ipynb").read_bytes()


@pytest.mark.parametrize("open_them", [False, True])
def test_the_files_that_may_have_ended_candide_are_not_opened_again_by_themselves(project, monkeypatch, open_them):
    monkeypatch.setattr(kept_edits, "_OPENED_AFTER", 60.0)
    with Run(project, "a.py") as run:
        run.edit("a.py", "mine\n")
        run.until(lambda: "a.py" in run.window._kept_edits._layout)
        run.kill()
    with Run(project) as run:
        window = run.window
        run.until(lambda: window.of_there.value)
        assert "ended while it opened" in window.of_text.value and not window._documents
        (window.of_yes if open_them else window.of_no).value += 1
        if not open_them:
            run.until(lambda: "had edits" in window.of_text.value)
            assert "changed since" not in window.of_text.value and not window._documents
            window.of_yes.value += 1
        run.until(lambda: "a.py" in window._modified)
        assert window._documents["a.py"].text == "mine\n"
