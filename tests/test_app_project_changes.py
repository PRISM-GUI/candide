"""A code action that creates, renames or deletes files: shown, made, taken back."""

import concurrent.futures

import prism
import pytest

from candide.app import build_window
from candide.core.code_model import CodeAction, FileChange, ServerCommand, TextEdit
from candide.core.core import open_workspace
from candide.core.location import Position, Range
from candide.core.project_changes import paths_of


class _Server:
    def __init__(self, action, answer=(), renames=()):
        self._pool = concurrent.futures.ThreadPoolExecutor(1)
        self._action, self._answer, self._renames = action, list(answer), list(renames)

    def code_actions_async(self, _loc):
        return self._pool.submit(lambda: [self._action])

    def run_command_async(self, _path, _command):
        return self._pool.submit(lambda: self._answer)

    def rename_async(self, _loc, _name):
        return self._pool.submit(lambda: self._renames)

    def __getattr__(self, name):
        if not name.endswith("_async"):
            raise AttributeError(name)
        return lambda *_: self._pool.submit(lambda: [])


_FILES = {"a.py": "import b\nclass A: pass\n", "b.py": "x = 1\n", "old.py": "gone = 1\n"}


def _edit(path, line, start, end, text):
    return TextEdit(path, Range(Position(line, start), Position(line, end)), text)


_MOVE = [
    _edit("a.py", 0, 7, 8, "c"),
    FileChange("create", "new/a_class.py"),
    _edit("new/a_class.py", 0, 0, 0, "class A: pass\n"),
    FileChange("rename", "b.py", "c.py"),
    _edit("c.py", 0, 4, 5, "2"),
    FileChange("delete", "old.py"),
]


@pytest.fixture
def opened(tmp_path, monkeypatch):
    windows = []

    def make(changes=_MOVE, command=None, **server):
        for name, text in _FILES.items():
            (tmp_path / name).write_text(text, encoding="utf-8")
        core = open_workspace(tmp_path)
        monkeypatch.setitem(core.code_model._providers, "python", _Server(CodeAction("Move A", "", False, list(changes), command), **server))
        windows.append(build_window(core))
        return windows[-1]

    yield make
    for window in windows:
        window.close()


def _choose(app, window, *files):
    for path in files:
        window.open_file(path)
        app.wait_until(lambda: window.current_path == path, 5)
    window._post(window._changing.quick_fix)
    app.wait_until(lambda: window.quick_open.open, 5)
    window._post(lambda: window._quick.open_row(0))


def _press(app, window, button):
    app.wait_until(lambda: window.pc_popup.open, 5)
    window._post(lambda: setattr(button, "value", button.value + 1))
    app.wait_until(lambda: not window.pc_popup.open, 5)


def _on_disk(root):
    return {path.relative_to(root).as_posix(): path.read_text() for path in root.rglob("*.py")}


def test_it_is_shown_made_and_taken_back(opened, tmp_path):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "old.py", "b.py", "a.py")
        app.wait_until(lambda: window.pc_popup.open, 5)
        assert window.pc_text.value == "Create new/a_class.py\nRename b.py to c.py\nDelete old.py\nEdit a.py\nEdit c.py"
        assert _on_disk(tmp_path) == _FILES
        assert not window._changes.can_undo
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: "done" in window.status.value, 5)
        assert _on_disk(tmp_path) == {"a.py": _FILES["a.py"], "new/a_class.py": "class A: pass\n", "c.py": "x = 1\n"}
        assert window._documents["a.py"].text == "import c\nclass A: pass\n"
        assert window._documents["c.py"].text == "x = 2\n"
        assert set(window.open_files.to_list()) == {"a.py", "c.py"}

        window._post(lambda: window._edit_chosen("Undo File Changes"))
        app.wait_until(lambda: window.status.value == "The files are as they were", 5)
        assert _on_disk(tmp_path) == _FILES
        assert window._documents["a.py"].text == _FILES["a.py"]
        assert window._documents["b.py"].text == _FILES["b.py"]
        assert not window._changes.can_undo


def test_cancelled_nothing_is_done(opened, tmp_path):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        _press(app, window, window.pc_no)
        assert _on_disk(tmp_path) == _FILES and not window._changes.can_undo


def test_what_changed_since_is_left(opened, tmp_path):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: "done" in window.status.value, 5)
        (tmp_path / "new/a_class.py").write_text("mine\n")
        window._post(window._changes.undo)
        app.wait_until(lambda: window.status.value.startswith("The files are"), 5)
        assert window.status.value == "The files are as they were; left as they are: new/a_class.py"
        assert _on_disk(tmp_path) == _FILES | {"new/a_class.py": "mine\n"}


def test_files_that_changed_while_it_was_shown_are_not_touched(opened, tmp_path):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        app.wait_until(lambda: window.pc_popup.open, 5)
        (tmp_path / "b.py").write_text("y = 1\n")
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: window.status.value == "Move A: the files changed meanwhile, try again", 5)
        assert (tmp_path / "old.py").exists() and not (tmp_path / "new").exists()


def test_outside_the_project_it_is_refused(opened, tmp_path):
    window = opened([FileChange("create", "../stolen.py")])
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        app.wait_until(lambda: window.status.value.startswith("Move A: it would change ../stolen.py"), 5)
        assert not window.pc_popup.open


def test_a_step_that_fails_takes_the_others_back(opened, tmp_path, monkeypatch):
    window = opened()

    def fail(_change):
        raise OSError("disk full")

    monkeypatch.setattr(window._changes, "_delete", fail)
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: window.status.value == "Move A: disk full; nothing was changed", 5)
        assert _on_disk(tmp_path) == _FILES and window._documents["a.py"].text == _FILES["a.py"]


def test_the_files_a_command_answers_with_are_shown_too(opened, tmp_path):
    window = opened([], ServerCommand("move"), answer=[FileChange("delete", "old.py")])
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: not (tmp_path / "old.py").exists(), 5)


def test_a_rename_the_server_asks_the_editor_for(opened):
    window = opened([_edit("a.py", 1, 6, 7, "B")], ServerCommand("editor.action.rename"))
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        app.wait_until(lambda: window.rename_popup.open, 5)
        assert window._documents["a.py"].text == "import b\nclass B: pass\n"


def test_renaming_a_symbol_can_rename_a_file(opened, tmp_path):
    window = opened(renames=[_edit("a.py", 0, 7, 8, "c"), FileChange("rename", "b.py", "c.py")])
    with prism.headless(window, timeout=30) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window._documents["a.py"].set_caret(0, 7)
        app.wait_until(lambda: window._documents["a.py"].caret == (0, 7), 5)
        window._post(window._renaming.show_rename)
        app.wait_until(lambda: window.rename_popup.open, 5)
        window._post(lambda: window._renaming.rename("c"))
        app.wait_until(lambda: window.pc_popup.open, 5)
        assert window.pc_title.value == "Rename b to c"
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: (tmp_path / "c.py").exists(), 5)
        assert window._documents["a.py"].text == "import c\nclass A: pass\n"


@pytest.mark.parametrize("change", [FileChange("create", "new/link/stolen.py"), FileChange("delete", "new/link/theirs.py", lenient=True), FileChange("rename", "old.py", "new/link/old.py")])
def test_a_link_an_earlier_step_puts_in_the_way_is_not_followed(opened, tmp_path, tmp_path_factory, change):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "theirs.py").write_text("theirs\n")
    window = opened([FileChange("rename", "folder", "new"), change])
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder/link").symlink_to(outside)
    with prism.headless(window, timeout=30) as app:
        _choose(app, window, "a.py")
        _press(app, window, window.pc_yes)
        app.wait_until(lambda: window.status.value.startswith("Move A:"), 5)
        assert window.status.value == f"Move A: {paths_of(change)[-1]} is not the project's; nothing was changed"
        assert [path.name for path in outside.iterdir()] == ["theirs.py"]
        assert (tmp_path / "folder/link").is_symlink() and (tmp_path / "old.py").exists() and not (tmp_path / "new").exists()
