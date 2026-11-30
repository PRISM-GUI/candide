import pathlib

import pytest

prism = pytest.importorskip("prism")

from candide.app import build_window, problems_text
from candide.core.core import open_workspace
from candide.ui.files import FileTree


def test_the_tree_lists_folders_then_files(tmp_path):
    tree = FileTree(tmp_path, ["b.py", "a.py", "src/z.py", "src/a.py"])

    root = tree.root_at(0)
    children = [tree.child_at(root, index) for index in range(tree.child_count(root))]

    assert [tree.label(node) for node in children] == ["src", "a.py", "b.py"]
    source = tree.id_of("src")
    nested = [tree.child_at(source, index) for index in range(tree.child_count(source))]
    assert [tree.label(node) for node in nested] == ["a.py", "z.py"]
    assert tree.has_children(tree.id_of("a.py")) is False


def test_picking_a_file_opens_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_text == "x = 1\n", 5)
        assert window.current_path == "a.py"
        assert window.current_language == "python"
    finally:
        window.close()


def test_save_writes_the_file(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.source.set_text("x = 2\n")
            window.save.value = 1
            app.wait_until(lambda: path.read_text(encoding="utf-8") == "x = 2\n", 5)
        assert path.read_text(encoding="utf-8") == "x = 2\n"
        assert window.modified is False
    finally:
        window.close()


def test_problems_text_formats_diagnostics():
    rows = [
        {"line": 0, "col": 4, "severity": "error", "message": "bad type"},
        {"line": 2, "col": 0, "severity": "warning", "message": "unused"},
    ]

    assert problems_text(rows) == "0:4 error bad type\n2:0 warning unused"
    assert problems_text([]) == ""


def test_a_file_argument_opens_its_folder_and_the_file(tmp_path, monkeypatch):
    from candide import __main__

    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    captured = []

    def fake_run(window, title=None):
        captured.append(window)

    monkeypatch.setattr(__main__.prism, "run", fake_run)
    __main__.main([str(path)])

    window = captured[0]
    assert window.core.workspace.root == pathlib.Path(tmp_path).resolve()
    assert window.current_path == "a.py"


def test_the_layout_is_saved_and_restored(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    window.layout.value = prism.dock_split(prism.dock_group("files"))
    saved = window.layout.value
    window.close()

    core = open_workspace(tmp_path)
    restored = build_window(core)
    try:
        assert restored.layout.value == saved
    finally:
        restored.close()
