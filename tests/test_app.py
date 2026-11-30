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
            window._documents["a.py"].set_text("x = 2\n")
            window.save_current()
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


def test_the_default_layout_gives_the_tree_less_room(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        layout = core.panels.default_layout()
        assert layout["vertical"] is True
        assert layout["sizes"] == [720.0, 140.0]
        side_by_side = layout["parts"][0]
        assert side_by_side["sizes"] == [240.0, 960.0]
    finally:
        window.close()


def test_an_old_layout_file_is_ignored(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    old = {
        "panels": ["files"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.json").write_text(json.dumps(old), encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout()
    finally:
        window.close()


def test_a_version_2_layout_is_restored(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    saved = {
        "panels": ["files"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.json").write_text(
        json.dumps({"version": 2, "layout": saved}), encoding="utf-8"
    )
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == saved
    finally:
        window.close()


def test_every_panel_builds(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    errors = []
    prism.on_error(errors.append)
    try:
        prism._texts(window)
        assert errors == []
    finally:
        prism.on_error(None)
        window.close()


def test_a_facts_change_from_another_thread_updates_the_problems(tmp_path):
    import threading

    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            fact = Fact(
                kind="diagnostic",
                location=Location("a.py", Range(Position(0, 0), Position(0, 1))),
                source="lsp:python",
                version=0,
                message="bad type",
                data={"severity": "error"},
            )
            thread = threading.Thread(
                target=core.facts.replace, args=("lsp:python", "a.py", [fact])
            )
            thread.start()
            thread.join()
            app.wait_until(lambda: "bad type" in window.problems.text, 5)
        assert "0:0 error bad type" == window.problems.text
    finally:
        window.close()


def test_the_tree_is_rebuilt_on_the_logic_thread(tmp_path):
    import threading

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    calls = []
    rebuild = window.tree_source.set_files

    def spy(files):
        calls.append(prism.is_logic_thread())
        rebuild(files)

    window.tree_source.set_files = spy
    try:
        with prism.headless(window, timeout=10) as app:
            thread = threading.Thread(
                target=window._workspace_changed, args=({"a.py"},)
            )
            thread.start()
            thread.join()
            app.wait_until(lambda: calls, 5)
        assert calls == [True]
    finally:
        window.close()


def test_problems_refresh_happens_on_the_logic_thread(tmp_path):
    import threading

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    threads = []
    refresh = window._refresh_problems

    def spy():
        threads.append(prism.is_logic_thread())
        refresh()

    window._refresh_problems = spy
    try:
        with prism.headless(window, timeout=10) as app:
            thread = threading.Thread(target=window._facts_changed, args=("a.py",))
            thread.start()
            thread.join()
            app.wait_until(lambda: threads, 5)
        assert threads == [True]
    finally:
        window.close()


def test_unsaved_edits_survive_switching_files(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 99\n")
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.current_text == "x = 99\n"
        assert window.modified is True
        assert "modified" in window.status.value
        assert path.read_text(encoding="utf-8") == "x = 1\n"
    finally:
        window.close()


def test_opening_two_files_adds_two_tabs_and_selects_the_second(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
        assert window.shown.value == 1
        assert window.current_text == "y = 2\n"
    finally:
        window.close()


def test_picking_an_open_file_selects_its_tab_without_adding_one(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.shown.value == 0, 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
        assert window.current_path == "a.py"
        assert window.current_text == "x = 1\n"
    finally:
        window.close()


def test_editing_one_tab_does_not_change_the_other(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._documents["b.py"].set_text("y = 3\n")
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.current_text == "x = 1\n"
        assert window._documents["b.py"].text == "y = 3\n"
    finally:
        window.close()


def test_a_cpp_file_gets_the_cpp_language(tmp_path):
    (tmp_path / "a.cpp").write_text("int main() {}\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.cpp")
            app.wait_until(lambda: window.current_path == "a.cpp", 5)
        assert window._documents["a.cpp"].language == "cpp"
        assert window.current_language == "cpp"
    finally:
        window.close()


def test_closing_a_tab_removes_it_and_selects_the_neighbour(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.open_files.erase(1)
            app.wait_until(lambda: window.open_files.to_list() == ["a.py"], 5)
        assert window.shown.value == 0
        assert window.current_path == "a.py"
    finally:
        window.close()


def test_closing_an_unsaved_tab_keeps_its_buffer(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 99\n")
            window.open_files.erase(0)
            app.wait_until(lambda: "unsaved" in window.status.value, 5)
        assert "unsaved" in window.status.value
        assert window._documents["a.py"].text == "x = 99\n"
        assert path.read_text(encoding="utf-8") == "x = 1\n"
    finally:
        window.close()


def test_closing_a_tab_before_the_shown_one_keeps_the_shown_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "c.py").write_text("z = 3\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            for name in ("a.py", "b.py", "c.py"):
                window.files.selected = window.tree_source.id_of(name)
                app.wait_until(lambda name=name: window.current_path == name, 5)
            window.open_files.erase(0)
            app.wait_until(lambda: window.open_files.to_list() == ["b.py", "c.py"], 5)
        assert window.current_path == "c.py"
        assert window.shown.value == 1
        assert core.documents.get("b.py") is not None
        assert core.documents.get("c.py") is not None
    finally:
        window.close()


def test_closing_a_tab_after_a_drag_closes_the_right_file(tmp_path):
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text(f"{name}\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            for name in ("a.py", "b.py", "c.py"):
                window.files.selected = window.tree_source.id_of(name)
                app.wait_until(lambda name=name: window.current_path == name, 5)
            window.open_files.move(0, 2)
            app.wait_until(
                lambda: window.open_files.to_list() == ["b.py", "c.py", "a.py"], 5
            )
            window.open_files.erase(0)
            app.wait_until(lambda: window.open_files.to_list() == ["c.py", "a.py"], 5)
        assert core.documents.get("a.py") is not None
        assert core.documents.get("c.py") is not None
        assert core.documents.get("b.py") is None
        assert window.current_path == "c.py"
        assert window.status.value == "c.py"
    finally:
        window.close()


def test_reopening_a_closed_file_reloads_it_from_disk(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_files.erase(0)
            app.wait_until(lambda: window.current_path is None, 5)
            path.write_text("x = 2\n", encoding="utf-8")
            window.files.selected = None
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_text == "x = 2\n", 5)
        assert window.current_text == "x = 2\n"
        assert window.modified is False
        assert core.documents.get("a.py").text == "x = 2\n"
    finally:
        window.close()


def test_save_writes_only_the_selected_file(tmp_path):
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("x = 1\n", encoding="utf-8")
    b.write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._documents["b.py"].set_text("y = 3\n")
            window.save_current()
            app.wait_until(lambda: b.read_text(encoding="utf-8") == "y = 3\n", 5)
        assert a.read_text(encoding="utf-8") == "x = 1\n"
        assert b.read_text(encoding="utf-8") == "y = 3\n"
    finally:
        window.close()


def test_a_failing_layout_save_does_not_skip_close(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    closed = []
    close_core = core.close

    def record():
        closed.append(True)
        close_core()

    def explode():
        raise OSError("disk full")

    core.close = record
    window._save_layout = explode
    window.close()

    assert closed == [True]


def test_a_close_error_does_not_hide_the_run_error(tmp_path, monkeypatch):
    from candide import __main__

    class FakeWindow:
        def __init__(self, core):
            self.core = core

        def close(self):
            self.core.close()
            raise OSError("close failed")

    monkeypatch.setattr(
        __main__, "build_window", lambda core, initial=None: FakeWindow(core)
    )

    def explode(*args, **kwargs):
        raise RuntimeError("run failed")

    monkeypatch.setattr(__main__.prism, "run", explode)
    with pytest.raises(RuntimeError, match="run failed"):
        __main__.main([str(tmp_path)])


def test_a_wrong_layout_shape_falls_back_to_the_default(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    (candide_dir / "layout.json").write_text('{"foo": 1}', encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout()
    finally:
        window.close()


def test_a_layout_naming_an_unknown_panel_falls_back_to_the_default(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    layout = {
        "panels": ["ghost"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.json").write_text(
        json.dumps({"version": 2, "layout": layout}), encoding="utf-8"
    )
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout()
    finally:
        window.close()


def test_a_symlinked_candide_folder_is_not_used(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".candide").symlink_to(outside, target_is_directory=True)

    core = open_workspace(root)
    try:
        assert core.persist_dir is None
    finally:
        core.close()
    assert list(outside.iterdir()) == []


def test_saving_the_layout_replaces_a_symlink(tmp_path):
    import json

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text("keep", encoding="utf-8")
    link = candide_dir / "layout.json"
    link.symlink_to(target)

    core = open_workspace(tmp_path)
    window = build_window(core)
    window.close()

    assert target.read_text(encoding="utf-8") == "keep"
    assert not link.is_symlink()
    assert json.loads(link.read_text(encoding="utf-8"))


def test_a_planted_temp_symlink_is_not_written_through(tmp_path):
    import json

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep", encoding="utf-8")
    (candide_dir / "layout.json.tmp").symlink_to(target)

    core = open_workspace(tmp_path)
    window = build_window(core)
    window.close()

    assert target.read_text(encoding="utf-8") == "keep"
    assert json.loads((candide_dir / "layout.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["facts.duckdb", "facts.duckdb.wal"])
def test_a_symlinked_facts_file_is_not_opened(tmp_path, name):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.db"
    target.write_text("keep", encoding="utf-8")
    (candide_dir / name).symlink_to(target)

    core = open_workspace(tmp_path)
    try:
        assert core.persist_dir is None
    finally:
        core.close()

    assert target.read_text(encoding="utf-8") == "keep"


def test_picking_a_deleted_file_reports_it_is_gone(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        node = window.tree_source.id_of("a.py")
        (tmp_path / "a.py").unlink()

        window._selected([node])

        assert "gone" in window.status.value
    finally:
        window.close()


def test_ctrl_s_saves_through_the_file_menu(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core, tmp_path / "a.py")
    try:
        window._documents["a.py"].set_text("x = 3\n")
        prism._press_keys(window, ["Ctrl+S"])
        assert path.read_text(encoding="utf-8") == "x = 3\n"
    finally:
        window.close()


def test_the_file_tree_has_no_detail_panel(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert "No selection" not in prism._texts(window)
    finally:
        window.close()


def _window_with_files(tmp_path, names):
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {name}\n", encoding="utf-8")
    return build_window(open_workspace(tmp_path))


def test_the_go_to_file_item_opens_quick_open(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "src/b.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._menu_chosen("Go to File…")
            app.wait_until(lambda: window.quick_open.open, 5)
            assert window.quick_results.to_list() == ["a.py", "src/b.py"]
    finally:
        window.close()


def test_typing_filters_and_enter_opens_the_best_match(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "src/widget.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._menu_chosen("Go to File…")
            window.quick_query.value = "wdg"
            app.wait_until(lambda: window.quick_results.to_list() == ["src/widget.py"], 5)
            window.accept_quick_open()
            app.wait_until(lambda: window.current_path == "src/widget.py", 5)
            assert window.quick_open.open is False
    finally:
        window.close()


def test_picking_a_result_selects_the_tab_of_an_open_file(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "b.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.files.selected = window.tree_source.id_of("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._menu_chosen("Go to File…")
            app.wait_until(lambda: window.quick_results.to_list() == ["b.py", "a.py"], 5)
            window.quick_results.selected = 1
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
    finally:
        window.close()


def test_ctrl_p_opens_quick_open(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        prism._press_keys(window, ["Ctrl+P"])
        assert window.quick_open.open is True
        assert window.quick_results.to_list() == ["a.py"]
    finally:
        window.close()
