"""Renaming a file from the Files panel: its tab, its breakpoints and what names it follow."""

import concurrent.futures
import pathlib
import threading
import time

import prism
import pytest

from candide.app import build_window
from candide.core.code_model import TextEdit
from candide.core.core import open_workspace
from candide.core.location import Position, Range
from candide.core.panels import is_shown, panel_names


class _Server:
    """What the Python server answers to `file_moved_async`."""

    def __init__(self, edits=(), gate=None):
        self._pool = concurrent.futures.ThreadPoolExecutor(1)
        self._edits, self._gate, self.asked = list(edits), gate, []

    def file_moved_async(self, old, new):
        self.asked.append((old, new))
        return self._pool.submit(lambda: (self._gate and self._gate.wait(5), self._edits)[1])

    def __getattr__(self, name):
        if not name.endswith("_async"):
            raise AttributeError(name)
        return lambda *_: self._pool.submit(lambda: [])


@pytest.fixture
def project(tmp_path, monkeypatch):
    windows = []

    def make(files, server=None, rust=None):
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text, encoding="utf-8")
        core = open_workspace(tmp_path)
        monkeypatch.setitem(core.code_model._providers, "python", server or _Server())
        if rust is not None:
            monkeypatch.setitem(core.code_model._providers, "rust", rust)
        windows.append(build_window(core))
        return windows[-1]

    yield make
    for window in windows:
        window.close()


def _rename(app, window, path, name):
    window.files.selected = window.tree_source.id_of(path)
    app.wait_until(lambda: window.files.selected == window.tree_source.id_of(path), 5)
    window._files.menu_choice("Rename")
    app.wait_until(lambda: window.file_name_popup.open, 5)
    window._files.name_submitted(name)
    app.wait_until(lambda: window.status.value.startswith(("Renamed to", "Could not")), 15)


def _edit(path, line, start, end, text):
    return TextEdit(path, Range(Position(line, start), Position(line, end)), text)


def test_the_tab_follows_with_what_was_not_saved(project, tmp_path):
    window = project({"a.py": "x = 1\ny = 2\n", "b.py": ""})
    with prism.headless(window, timeout=30) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window._post(lambda: window._documents["a.py"].replace((0, 0), (0, 0), "z = 0\n"))
        app.wait_until(lambda: "a.py" in window._modified, 5)
        window._post(lambda: window._documents["a.py"].set_caret(2, 3))
        app.wait_until(lambda: window._documents["a.py"].caret == (2, 3), 5)

        _rename(app, window, "a.py", "n.py")

        app.wait_until(lambda: window.current_path == "n.py", 5)
        assert window.open_files.to_list().count("n.py") == 1 and "a.py" not in window.open_files.to_list()
        assert window._modified == {"n.py"}
        assert (tmp_path / "n.py").read_text() == "x = 1\ny = 2\n"
        app.wait_until(lambda: window._documents["n.py"].caret == (2, 3), 5)

        window._post(window._save)
        app.wait_until(lambda: not window._modified, 5)
    assert (tmp_path / "n.py").read_text() == "z = 0\nx = 1\ny = 2\n"
    assert not (tmp_path / "a.py").exists()


def test_the_tab_in_front_stays_in_front(project):
    window = project({"a.py": "", "b.py": ""})
    with prism.headless(window, timeout=30) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        _rename(app, window, "a.py", "n.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        assert {"b.py", "n.py"} <= set(window.open_files.to_list())


def _tabs(window):
    return [name for name in panel_names(window.layout.value) if name in window.open_files.to_list()]


def test_the_tab_keeps_its_place_in_the_row(project):
    window = project({name: "" for name in ("a.py", "b.py", "c.py", "nb.ipynb")})
    with prism.headless(window, timeout=30) as app:
        for name in ("a.py", "b.py", "c.py"):
            window.open_file(name)
            app.wait_until(lambda: window.current_path == name, 5)
        assert _tabs(window) == ["a.py", "b.py", "c.py"]
        _rename(app, window, "a.py", "n.py")
        app.wait_until(lambda: _tabs(window) == ["n.py", "b.py", "c.py"], 5)
        assert window.current_path == "c.py" and is_shown(window.layout.value, "c.py")
        window._post(lambda: setattr(window.current_file, "value", "b.py"))
        app.wait_until(lambda: window.current_path == "b.py", 5)
        _rename(app, window, "b.py", "m.py")
        app.wait_until(lambda: _tabs(window) == ["n.py", "m.py", "c.py"] and window.current_path == "m.py", 5)
        assert is_shown(window.layout.value, "m.py")


def test_breakpoints_and_recent_files_follow_a_folder(project):
    window = project({"src/a.py": "x = 1\ndef f():\n    y\n", "b.py": ""})
    with prism.headless(window, timeout=30) as app:
        window.open_file("src/a.py")
        app.wait_until(lambda: window.current_path == "src/a.py", 5)
        window._post(lambda: window.core.breakpoints.toggle("src/a.py", 0))
        app.wait_until(lambda: window.core.breakpoints.paths(), 5)
        window._documents["src/a.py"].close_section(1)
        app.wait_until(lambda: (1, 1, True) in [tuple(each) for each in window._documents["src/a.py"].sections], 5)
        _rename(app, window, "src", "lib")
        assert [head for head, _count, closed in window._documents["lib/a.py"].sections if closed] == [1]
        assert window.core.breakpoints.lines("lib/a.py") == [0]
        assert window.core.breakpoints.paths() == ["lib/a.py"]
        assert window._recent_files.paths() == ["lib/a.py"]
        app.wait_until(lambda: window.current_path == "lib/a.py", 5)


def test_what_imports_it_is_edited_open_or_not(project, tmp_path):
    edits = [_edit("b.py", 0, 7, 8, "n"), _edit("c.py", 0, 7, 8, "n"), _edit("pkg/a.py", 0, 7, 8, "k")]
    server = _Server(edits)
    window = project({"pkg/a.py": "import q\n", "b.py": "import a\n", "c.py": "import a\n"}, server)
    with prism.headless(window, timeout=30) as app:
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        _rename(app, window, "pkg/a.py", "n.py")
        assert server.asked == [("pkg/a.py", "pkg/n.py")]
        assert window._documents["b.py"].text == "import n\n"
        assert (tmp_path / "c.py").read_text() == "import n\n"
        assert (tmp_path / "pkg/n.py").read_text() == "import k\n"
        assert window.status.value == "Renamed to pkg/n.py, and in 3 files"


def test_a_file_typed_in_meanwhile_is_left_alone(project):
    gate = threading.Event()
    window = project({"a.py": "", "b.py": "import a\n"}, _Server([_edit("b.py", 0, 7, 8, "n")], gate))
    with prism.headless(window, timeout=30) as app:
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        window._files._name_kind, window._files._name_folder, window._files._name_current = "Rename", (), "a.py"
        window._files.name_submitted("n.py")
        window._post(lambda: window._documents["b.py"].replace((0, 0), (0, 0), "# "))
        app.wait_until(lambda: window._documents["b.py"].text.startswith("# "), 5)
        gate.set()
        app.wait_until(lambda: window.status.value.startswith("Renamed"), 10)
        assert window.status.value == "Renamed to n.py; still named in b.py"
        assert window._documents["b.py"].text == "# import a\n"


def test_a_source_and_its_header(project, tmp_path):
    window = project({"a.hpp": "", "a.cpp": '#include "a.hpp"\n', "meson.build": "executable('a', 'a.cpp')\n"})
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "a.hpp", "b.hpp")
        assert (tmp_path / "a.cpp").read_text() == '#include "b.hpp"\n'
        assert window.status.value == "Renamed to b.hpp, and in a.cpp"
        app.wait_until(lambda: window.tree_source.id_of("b.hpp") is not None, 5)
        _rename(app, window, "a.cpp", "b.cpp")
        app.wait_until(lambda: (tmp_path / "b.cpp").exists(), 5)
        assert (tmp_path / "meson.build").read_text() == "executable('a', 'b.cpp')\n"


def test_a_file_that_cannot_be_renamed_keeps_its_name(project, tmp_path):
    window = project({"a.py": "", "b.py": "import a\n"}, _Server([_edit("b.py", 0, 7, 8, "n")]))
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._moves._rename("gone.py", "n.py", {}, [_edit("b.py", 0, 7, 8, "n")], []))
        app.wait_until(lambda: window.status.value.startswith("Could not rename gone.py"), 5)
        assert (tmp_path / "b.py").read_text() == "import a\n"


def _read_elsewhere(monkeypatch, name, times):
    """`name` cannot be renamed at first, as on Windows while git or a virus scanner reads it. Gives what was tried."""
    rename, tried = pathlib.Path.rename, []

    def refused(path, target):
        if path.name == name:
            tried.append(path)
            if len(tried) <= times:
                raise PermissionError(13, "used by another process")
        return rename(path, target)

    monkeypatch.setattr(pathlib.Path, "rename", refused)
    monkeypatch.setattr("candide.core.files._READ_SECONDS", 5)  # as on Windows: elsewhere nothing is tried again
    return tried


def test_a_file_read_by_another_program_for_an_instant_is_renamed(project, tmp_path, monkeypatch):
    window = project({"a.txt": "one\n"})
    tried = _read_elsewhere(monkeypatch, "a.txt", 3)
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "a.txt", "n.txt")
        assert window.status.value == "Renamed to n.txt" and len(tried) == 4
        assert (tmp_path / "n.txt").read_text() == "one\n"


def test_a_slow_language_server_is_waited_for_once(project, monkeypatch):
    """Its start, until it is ready, and its answer share one wait."""
    monkeypatch.setattr("candide.ui.file_moves._WAIT_SECONDS", 1.0)
    server, allowed = _Server(gate=threading.Event()), []
    server.wait_ready = lambda seconds: (allowed.append(seconds), time.sleep(0.4))[0] is None
    window = project({"a.py": "", "b.py": "import a\n"}, server)
    opened = window.core.documents.open
    monkeypatch.setattr(window.core.documents, "open", lambda *given, **named: (time.sleep(0.4), opened(*given, **named))[1])
    began = time.monotonic()
    window._moves._edits("a.py", "n.py", {})
    assert server.asked and allowed[0] <= 0.6 and time.monotonic() - began < 1.6


def test_a_link_out_of_the_project_is_not_written_through(project, tmp_path):
    outside = tmp_path / "outside.cpp"
    outside.write_text('#include "a.hpp"\n')
    root = tmp_path / "project"
    root.mkdir()
    (root / "link.cpp").symlink_to(outside)
    (root / "a.hpp").write_text("")
    (root / "b.py").write_text("import a\n")
    window, left = build_window(open_workspace(root)), []
    try:
        with prism.headless(window, timeout=30) as app:
            _rename(app, window, "a.hpp", "b.hpp")
            assert window.status.value == "Renamed to b.hpp"
            for path in ("link.cpp", "../outside.cpp", str(outside)):  # whatever a language server names
                assert not window._moves._edit(path, path, [_edit(path, 0, 0, 1, "X")], {})
            window._post(lambda: left.extend(window._changing.apply_everywhere([_edit("link.cpp", 0, 0, 1, "X")])))
            app.wait_until(lambda: left == ["link.cpp"], 5)  # a renamed symbol, a quick fix
    finally:
        window.close()
    assert outside.read_text() == '#include "a.hpp"\n'


def test_a_file_moves_to_a_folder_picked_in_the_quick_popup(project, tmp_path):
    window = project({"src/a.cpp": '#include "a.hpp"\n', "src/a.hpp": "", "lib/x.txt": "", "src/in/y.txt": ""})
    with prism.headless(window, timeout=30) as app:
        window.files.selected = window.tree_source.id_of("src")
        app.wait_until(lambda: window.files.selected == window.tree_source.id_of("src"), 5)
        window._post(lambda: window._files.menu_choice("Move to\u2026"))
        app.wait_until(lambda: window.quick_open.open, 5)
        assert [label for label, _ in window._quick.choices] == ["lib"]  # not where it is, nor in itself
        window._post(lambda: setattr(window.quick_open, "open", False))

        window._post(lambda: window._files._move("src/a.cpp", "lib", "a.cpp"))
        app.wait_until(lambda: window.status.value.startswith("Renamed"), 10)
        assert (tmp_path / "lib/a.cpp").read_text() == '#include "../src/a.hpp"\n'
        window._post(lambda: window._files._move("lib/a.cpp", "", "a.cpp"))
        app.wait_until(lambda: (tmp_path / "a.cpp").exists(), 10)


def test_the_imports_of_a_python_file_moved(project, tmp_path):
    server = _Server()
    window = project({"a.py": "", "b.py": "import a\n", "c.py": "import a, (\n", "lib/x.txt": ""}, server)
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._files._move("a.py", "lib", "a.py"))
        app.wait_until(lambda: window.status.value.startswith("Renamed"), 10)
        assert window.status.value == "Renamed to lib/a.py, and in b.py; still named in c.py"
        assert (tmp_path / "b.py").read_text() == "from lib import a\n"
        assert server.asked == []


def test_a_new_name_without_a_language_server(project, tmp_path):
    window = project({"a.py": "", "b.py": "import a\n"})
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "a.py", "n.py")
        assert (tmp_path / "b.py").read_text() == "import n\n"


_MAIN_RS = "mod shapes;\n\nfn main() {\n    shapes::area(&c);\n}\n"


def test_a_rust_module_renamed_with_the_edits_of_its_server(project, tmp_path):
    edits = [_edit("src/main.rs", 0, 4, 10, "forms"), _edit("src/main.rs", 3, 4, 10, "forms")]
    window = project({"src/shapes.rs": "pub fn area() {}\n", "src/main.rs": _MAIN_RS}, rust=_Server(edits))
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "src/shapes.rs", "forms.rs")
        assert (tmp_path / "src/main.rs").read_text() == "mod forms;\n\nfn main() {\n    forms::area(&c);\n}\n"
        assert window.status.value == "Renamed to src/forms.rs, and in src/main.rs"


def test_a_rust_name_left_in_a_macro_is_said(project, tmp_path):
    main = 'mod shapes;\n\nfn main() {\n    println!("{}", shapes::area(&c));\n}\n'
    window = project({"src/shapes.rs": "pub fn area() {}\n", "src/main.rs": main}, rust=_Server([_edit("src/main.rs", 0, 4, 10, "forms")]))
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "src/shapes.rs", "forms.rs")
        assert (tmp_path / "src/main.rs").read_text() == 'mod forms;\n\nfn main() {\n    println!("{}", shapes::area(&c));\n}\n'
        assert window.status.value == "Renamed to src/forms.rs; still named in src/main.rs"


def test_a_rust_module_no_server_named_is_left_by_hand(project, tmp_path):
    window = project({"src/shapes.rs": "pub fn area() {}\n", "src/main.rs": _MAIN_RS}, rust=_Server())
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "src/shapes.rs", "forms.rs")
        assert (tmp_path / "src/main.rs").read_text() == _MAIN_RS
        assert window.status.value == "Renamed to src/forms.rs; still named in src/main.rs"


def test_the_tab_keeps_what_can_be_undone(project):
    window = project({"a.py": "x = 1\n"})
    with prism.headless(window, timeout=30) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        window._post(lambda: document.replace((0, 0), (0, 1), "y"))
        window._post(window._save)
        app.wait_until(lambda: not window._modified and document.text == "y = 1\n", 5)
        _rename(app, window, "a.py", "n.md")
        app.wait_until(lambda: window.current_path == "n.md", 5)
        assert window._documents["n.md"] is document and "n.md" in window._rendered
        window._post(lambda: window._edit_chosen("Undo"))
        app.wait_until(lambda: document.text == "x = 1\n" and window._modified == {"n.md"}, 5)
        assert window.core.documents.get("n.md").text == "x = 1\n" and window.core.documents.get("a.py") is None
        window._post(lambda: window.core.breakpoints.toggle("n.md", 0))
        app.wait_until(lambda: document.gutter_marks(), 5)


def test_a_module_named_in_strings_and_what_is_left(project, tmp_path):
    window = project({
        "pkg/__init__.py": "", "pkg/a.py": "f = 1\n", "pyproject.toml": '[project.scripts]\nx = "pkg.a:f"\n',
        "test_a.py": 'patch("pkg.a.f")\n', "test_b.py": 'patch("pkg.a.gone")\n',
    })
    with prism.headless(window, timeout=30) as app:
        _rename(app, window, "pkg/a.py", "n.py")
        assert (tmp_path / "pyproject.toml").read_text() == '[project.scripts]\nx = "pkg.n:f"\n'
        assert (tmp_path / "test_a.py").read_text() == 'patch("pkg.n.f")\n'
        assert window.status.value == "Renamed to pkg/n.py, and in 2 files; still named in test_b.py"


_OUTSIDE = {"a.py": "def f(): pass\n", "b.py": "import a\na.f()\n", "c.py": "import a\n"}


def _look_begun(app, window):
    app.wait_until(lambda: window._moves.outside._known, 10)


def test_a_file_renamed_outside_is_followed_and_the_rest_offered(project, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.outside_moves._QUIET_SECONDS", 0.2)
    window = project(_OUTSIDE)
    with prism.headless(window, timeout=60) as app:
        for path in ("b.py", "a.py"):
            window.open_file(path)
            app.wait_until(lambda: window.current_path == path, 5)
        _look_begun(app, window)
        (tmp_path / "a.py").rename(tmp_path / "n.py")
        app.wait_until(lambda: window.current_path == "n.py", 10)
        assert set(window.open_files.to_list()) == {"b.py", "n.py"}
        app.wait_until(lambda: window.of_there.value, 10)
        assert window.of_text.value == "a.py is now n.py: 2 files still name it as before."
        assert (tmp_path / "c.py").read_text() == "import a\n"
        window._post(lambda: setattr(window.of_yes, "value", window.of_yes.value + 1))
        app.wait_until(lambda: window.status.value == "a.py is now n.py, and in 2 files", 10)
        assert window._documents["b.py"].text == "import n\nn.f()\n" and (tmp_path / "c.py").read_text() == "import n\n"


def test_the_offer_goes_once_an_agent_has_changed_the_rest(project, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.outside_moves._QUIET_SECONDS", 0.2)
    window = project(_OUTSIDE)
    with prism.headless(window, timeout=60) as app:
        _look_begun(app, window)
        (tmp_path / "a.py").rename(tmp_path / "n.py")
        app.wait_until(lambda: window.of_there.value, 15)
        (tmp_path / "b.py").write_text("import n\n")
        (tmp_path / "c.py").write_text("import n\n")
        app.wait_until(lambda: not window.of_there.value, 15)
        assert not window._moves.outside._waiting


def test_what_candide_renames_is_not_offered(project, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.outside_moves._QUIET_SECONDS", 0.2)
    window = project(_OUTSIDE | {"pkg/x.py": "import gone\n", "d.py": "import a, (\n"})
    with prism.headless(window, timeout=60) as app:
        _look_begun(app, window)
        _rename(app, window, "a.py", "n.py")
        app.wait_until(lambda: "n.py" in window._moves.outside._known, 10)
        app.wait_until(lambda: not window._moves.outside._ours, 5)
        assert not window._moves.outside._waiting and not window.of_there.value


def test_a_typescript_file_renamed_outside(project, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.outside_moves._QUIET_SECONDS", 0.2)
    window = project({"a.ts": "export const x = 1\n", "main.ts": "import { x } from './a'\n"})
    with prism.headless(window, timeout=60) as app:
        _look_begun(app, window)
        (tmp_path / "a.ts").rename(tmp_path / "n.ts")
        app.wait_until(lambda: window.of_there.value, 10)
        assert window.of_text.value == "a.ts is now n.ts: 1 file still names it as before."
        window._post(lambda: setattr(window.of_yes, "value", window.of_yes.value + 1))
        app.wait_until(lambda: (tmp_path / "main.ts").read_text() == "import { x } from './n'\n", 10)
