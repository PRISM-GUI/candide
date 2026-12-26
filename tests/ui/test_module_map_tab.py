"""The Module map tab: a folder's modules drawn or in a matrix, and what a click opens."""

import types

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.location import Location, Position, Range
from candide.core.module_map import FolderView, Node, folder_view
from candide.ui.module_map_tab import MATRIX, MODULES_KEY, VIEWS, MatrixRows, ModuleMap, module_plan
from candide.ui.symbol_graph_panel import MoreSource


class Spy:
    """A diagram that notes what is asked of it."""

    def __init__(self):
        self._diagram, self.calls = prism.Diagram(), []

    def __getattr__(self, name):
        attribute = getattr(self._diagram, name)
        return lambda *args, **more: (self.calls.append(name), attribute(*args, **more))[1]


class Env:
    def __init__(self, root):
        self.core = types.SimpleNamespace(
            module_map=None, workspace=types.SimpleNamespace(root=root), post=lambda call: call()
        )
        self.queue = None  # a list makes the worker's jobs wait until the test runs them
        self.said, self.opened, self.listed = [], [], []
        self.more, self.matrix, self.spy = MoreSource(), MatrixRows(), Spy()
        self.map = ModuleMap(
            self.core,
            self.spy,
            self.matrix,
            open_at=self.opened.append,
            say=self.said.append,
            show_list=self.listed.append,
            more=self.more,
            spawn=lambda work: work() if self.queue is None else self.queue.append(work),
        )

    def titles(self):
        return [card.title for card in self.map.plan.cards]

    def edges(self):
        titles = self.titles()
        return {(titles[a], titles[b]) for a, b in self.map.plan.links}

    def activate(self, title):
        self.map.activated(self.map.card_id(self.titles().index(title)))


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def make(project):
    return Env(project)


class FakeModules:
    """A module map plugin: a view per folder, a partial flag, and observers."""

    def __init__(self, views, partial=False):
        self._views = views
        self.partial = partial
        self.observers = []
        self.calls = []

    def view(self, folder):
        self.calls.append(folder)
        return self._views[folder]

    def observe(self, callback):
        self.observers.append(callback)

        def unsubscribe():
            if callback in self.observers:
                self.observers.remove(callback)

        return unsubscribe


def test_module_plan_makes_a_card_per_node_with_their_weights():
    view = FolderView(
        "src",
        (
            Node("src/a.py", "file", 1),
            Node("src/b", "folder", 3),
            Node("/usr/lib/x.py", "outside", 1),
            Node("src", "more", 5, ("src/c", "src/d", "src/e", "src/f", "src/g")),
        ),
        ((0, 1, 2), (1, 2, 1)),
    )
    plan = module_plan(view)
    assert [c.title for c in plan.cards] == ["a.py", "b/", "/usr/lib/x.py", "+5 more"]
    assert [c.family for c in plan.cards] == ["file", "folder", "outside", "more"]
    assert [c.target for c in plan.cards] == list(view.nodes)
    assert [c.tooltip for c in plan.cards] == [
        "src/a.py",
        "src/b · 3 files",
        "/usr/lib/x.py · 1 files",
        "5 files",
    ]
    assert plan.links == ((0, 1), (1, 2))
    assert plan.weights == (2, 1)
    assert plan.pinned == ()


def test_show_draws_the_folder_view_and_says_its_status(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1), Node("b.py", "file", 1)), ((0, 1, 1),))
    env.core.module_map = FakeModules({"": view})
    env.map.show()
    assert env.titles() == ["a.py", "b.py"]
    assert env.edges() == {("a.py", "b.py")}
    assert env.said[-1] == "2 modules. Click a link to see where one uses the other"


def test_show_normalises_the_folder(project):
    env = make(project)
    fake = FakeModules({"src": FolderView("src", (Node("src/a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.map.show("./src")
    assert fake.calls == ["src"]
    assert env.titles() == ["a.py"]
    env.map.show("src/")
    assert fake.calls == ["src", "src"]


def test_show_while_partial_says_so(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())}, partial=True)
    env.map.show()
    assert "Reading the imports…" in env.said
    assert env.said[-1] == "1 module; reading the imports… the map is not complete"


def test_activating_a_folder_card_shows_that_folder_and_back_returns(project):
    env = make(project)
    outer = FolderView("", (Node("app", "folder", 1), Node("src", "folder", 1)), ())
    inner = FolderView("src", (Node("src/a.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": outer, "src": inner})
    env.map.show()
    assert env.titles() == ["app/", "src/"]
    env.activate("src/")
    assert env.titles() == ["a.py"]
    assert env.said[-1] == "1 module"
    env.map.back()
    assert env.titles() == ["app/", "src/"]
    assert env.said[-1] == "2 modules"


def test_activating_a_file_card_opens_it_at_the_top(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.map.show()
    env.activate("a.py")
    assert env.opened == [Location("a.py", Range(Position(0, 0), Position(0, 0)))]
    assert env.titles() == ["a.py"]  # the folder view stays


def test_the_more_card_lists_its_folded_paths_and_rows_navigate(project):
    env = make(project)
    (project / "c.py").write_text("y = 1\n", encoding="utf-8")
    view = FolderView("", (Node("a.py", "file", 1), Node("", "more", 3, ("b", "c.py"))), ())
    inner = FolderView("b", (Node("b/1.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": view, "b": inner})
    env.map.show()
    env.activate("+2 more")
    assert env.listed[-1] is True
    assert [env.more.label(env.more.root_at(i)) for i in range(env.more.root_count())] == ["b", "c.py"]
    env.map.more_chosen(env.more.root_at(1))  # a file row opens the file
    assert env.opened == [Location("c.py", Range(Position(0, 0), Position(0, 0)))]
    env.map.more_chosen(env.more.root_at(0))  # a folder row navigates into it
    assert env.titles() == ["1.py"]
    assert env.said[-1] == "1 module"


def test_a_failing_module_read_says_so_and_reads_again(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1),), ())
    fake = FakeModules({"": view})
    env.core.module_map = fake
    env.map.show()
    assert env.titles() == ["a.py"]

    def broken(folder):
        raise ValueError("boom")

    fake.view = broken
    for callback in list(fake.observers):
        callback()
    assert env.said[-1] == "Could not read the map: boom"
    fake.view = lambda folder: view  # the read must not stay pending forever
    for callback in list(fake.observers):
        callback()
    assert env.titles() == ["a.py"]
    assert env.said[-1] == "1 module"


def test_show_without_the_plugin_says_it_is_unavailable(project):
    env = make(project)
    env.map.show()
    assert env.said[-1] == "The module map is not available"
    assert env.titles() == []


def test_a_map_update_redraws_the_shown_folder_without_fitting(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.map.show()
    env.spy.calls.clear()
    fake._views[""] = FolderView("", (Node("a.py", "file", 1), Node("b.py", "file", 1)), ((0, 1, 1),))
    for callback in list(fake.observers):
        callback()
    assert env.titles() == ["a.py", "b.py"]
    assert "clear" in env.spy.calls
    assert "fit" not in env.spy.calls


def test_show_hides_the_more_list(project):
    env = make(project)
    env.core.module_map = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.map.show()
    assert env.listed[-1] is False


def test_an_observer_update_reads_the_view_on_the_worker(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.queue = []  # spawn records the job instead of running it
    env.map.show()
    env.queue[0]()
    assert fake.calls == [""]
    for callback in list(fake.observers):
        callback()
    assert fake.calls == [""]  # the observer did not read the view on this thread
    env.spy.calls.clear()
    env.queue[-1]()  # the queued reread, not the first read again
    assert fake.calls == ["", ""]
    assert "clear" in env.spy.calls
    assert "fit" not in env.spy.calls


def test_an_update_during_a_reread_reads_again_once_it_ends(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.queue = []
    env.map.show()
    env.queue[0]()
    fake.observers[0]()
    fake.observers[0]()  # arrives while the first reread is still out
    assert len(env.queue) == 2
    env.queue[1]()
    assert len(env.queue) == 3  # the second update is not lost


def test_an_update_during_a_failing_reread_reads_again_once_it_ends(project):
    env = make(project)
    view = FolderView("", (Node("a.py", "file", 1),), ())
    fake = FakeModules({"": view})
    env.core.module_map = fake
    env.queue = []
    env.map.show()
    env.queue[0]()

    def broken(folder):
        raise ValueError("boom")

    fake.view = broken
    fake.observers[0]()
    fake.observers[0]()  # arrives while the failing reread is still out
    env.queue[1]()  # the reread fails
    assert len(env.queue) == 3  # the second update is not lost


def test_a_negative_more_row_does_nothing(project):
    env = make(project)
    (project / "c.py").write_text("y = 1\n", encoding="utf-8")
    view = FolderView("", (Node("a.py", "file", 1), Node("", "more", 3, ("b", "c.py"))), ())
    env.core.module_map = FakeModules({"": view})
    env.map.show()
    env.activate("+2 more")
    env.map.more_chosen(-1)
    assert env.opened == []


def test_the_status_drops_partial_when_the_scan_ends(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())}, partial=True)
    env.core.module_map = fake
    env.map.show()
    assert "not complete" in env.said[-1]
    fake.partial = False
    fake.observers[0]()
    assert env.said[-1] == "1 module"


def test_an_observer_fired_after_close_draws_nothing(project):
    env = make(project)
    fake = FakeModules({"": FolderView("", (Node("a.py", "file", 1),), ())})
    env.core.module_map = fake
    env.map.show()
    callback = fake.observers[0]
    env.map.close()
    env.spy.calls.clear()
    callback()
    assert "clear" not in env.spy.calls


def test_activating_an_outside_file_card_opens_it(project):
    (project / "setup.py").write_text("x = 1\n", encoding="utf-8")
    env = make(project)
    view = FolderView("src", (Node("src/a.py", "file", 1), Node("setup.py", "outside", 1)), ((0, 1, 1),))
    env.core.module_map = FakeModules({"src": view})
    env.map.show("src")
    env.activate("setup.py")
    assert env.opened == [Location("setup.py", Range(Position(0, 0), Position(0, 0)))]
    assert env.titles() == ["a.py", "setup.py"]  # the folder view stays


def test_activating_an_outside_file_looks_on_the_disk(project):
    (project / "setup.py").write_text("x = 1\n", encoding="utf-8")
    env = make(project)
    view = FolderView("src", (Node("src/a.py", "file", 1), Node("setup.py", "outside", 1)), ())
    env.core.module_map = FakeModules(
        {"src": view, "setup.py": FolderView("setup.py", (), ())}
    )
    env.map.show("src")
    env.activate("setup.py")
    assert env.opened == [Location("setup.py", Range(Position(0, 0), Position(0, 0)))]


def test_activating_an_outside_folder_card_navigates(project):
    env = make(project)
    outer = FolderView("", (Node("src", "folder", 1), Node("app", "folder", 1), Node("lib", "outside", 2)), ((0, 2, 1),))
    inner = FolderView("lib", (Node("lib/x.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": outer, "lib": inner})
    env.map.show()
    env.activate("lib")
    assert env.titles() == ["x.py"]


CIRCLE = FolderView(
    "",
    (Node("core", "folder", 4), Node("ui", "folder", 2), Node("setup.py", "outside", 1)),
    ((1, 0, 9), (0, 1, 1), (2, 1, 3)),
)


def test_the_matrix_puts_what_uses_the_others_first_and_a_circle_left_of_the_diagonal():
    rows = MatrixRows()
    rows.show(CIRCLE)
    assert [rows.cell_text(row, 0) for row in range(3)] == ["1  setup.py", "2  ui/", "3  core/"]
    assert [rows.header(col) for col in range(1, 4)] == ["1", "2", "3"]
    assert [[rows.cell_text(row, col) for col in range(1, 4)] for row in range(3)] == [["", "3", ""], ["", "", "9"], ["", "1", ""]]
    fine, circle, itself, empty = (rows.cell_fill(1, 3), rows.cell_fill(2, 2), rows.cell_fill(1, 2), rows.cell_fill(0, 3))
    assert fine.startswith("#4f8fd6") and circle.startswith("#e05555") and itself and empty is None
    assert int(fine[7:], 16) > int(circle[7:], 16) and len(fine) == 9
    assert rows.cell_tooltip(1, 3) == "ui/ uses core/ 9 times"
    assert rows.cell_tooltip(2, 2) == "core/ uses ui/ once: this closes a circle"
    assert rows.cell_tooltip(0, 3) == "setup.py does not use core/"


def test_an_empty_folder_is_an_empty_matrix():
    rows = MatrixRows()
    rows.show(FolderView("", (), ()))
    assert (rows.row_count(), rows.column_count()) == (0, 1)


def test_what_is_outside_is_left_out_and_the_direction_is_chosen(project):
    env = make(project)
    env.core.module_map = FakeModules({"": CIRCLE})
    env.map.show()
    env.spy.calls.clear()
    env.map.look("Top to bottom", False)
    assert env.titles() == ["core/", "ui/"] and env.edges() == {("ui/", "core/"), ("core/", "ui/")}
    assert "set_direction" in env.spy.calls and "fit" in env.spy.calls
    env.spy.calls.clear()
    env.map.look(MATRIX, True)
    assert env.matrix.row_count() == 3 and not env.spy.calls  # the drawing is not seen


def test_a_row_of_the_matrix_opens_its_folder_and_up_and_back_walk(project):
    env = make(project)
    inner = FolderView("core", (Node("core/x.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": CIRCLE, "core": inner})
    env.map.show()
    env.map.row_activated(2)
    assert env.map.folder == "core" and env.titles() == ["x.py"]
    env.map.up()
    assert env.map.folder == ""
    env.map.back()
    assert env.map.folder == "core"
    env.map.back()
    env.map.back()
    env.map.up()  # nothing is above the project
    assert env.map.folder == ""


def test_a_folder_asked_for_during_a_read_is_the_one_shown(project):
    env = make(project)
    inner = FolderView("core", (Node("core/x.py", "file", 1),), ())
    env.core.module_map = FakeModules({"": CIRCLE, "core": inner})
    env.queue = []
    env.map.show()
    env.map.show("core")
    env.queue.pop(0)()
    assert env.titles() == []
    env.queue.pop(0)()
    assert env.titles() == ["x.py"] and "fit" in env.spy.calls


def test_a_tab_closed_stops_reading(project):
    env = make(project)
    fake = env.core.module_map = FakeModules({"": CIRCLE})
    env.map.show()
    env.map.leave()
    assert fake.observers == [] and env.map.folder is None
    env.map.show()
    assert len(fake.observers) == 1 and fake.calls == ["", ""]


def test_the_window_opens_the_map_in_a_tab(tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "__init__.py").write_text("")
    (tmp_path / "core" / "x.py").write_text("y = 2\n")
    (tmp_path / "a.py").write_text("import core.x\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            assert window.core.commands.run("graph.show_modules", folder="") is None
            app.wait_until(lambda: MODULES_KEY in window.open_files.to_list() and window.mm_note.value.startswith("2 modules"), 10)
            assert window.mm_folder.value == "The whole project" and window._tab_title(MODULES_KEY) == "Module map"
            ways = lambda: (window.mm_can_back.value, window.mm_can_up.value)  # noqa: E731
            assert ways() == (False, False)
            window._post(lambda: window._modules.map.show("core"))
            app.wait_until(lambda: ways() == (True, True), 5)
            window._post(window._modules.map.back)
            app.wait_until(lambda: ways() == (False, False) and window.mm_note.value.startswith("2 modules"), 10)
            window.mm_view.value = MATRIX
            app.wait_until(lambda: window.mm_as_matrix.value and not window.mm_drawn.value, 5)
            assert [window.mm_rows.cell_text(row, 0) for row in range(2)] == ["1  a.py", "2  core/"]
            window._post(lambda: window.open_files.erase(window.open_files.to_list().index(MODULES_KEY)))
            app.wait_until(lambda: window._modules.map.folder is None, 5)
            assert VIEWS[0] == "Left to right"
    finally:
        window.close()


def test_the_whole_project_opens_where_its_code_is(project):
    env = make(project)
    views = {"": folder_view([], ["src/app/a.py", "src/app/b.py", "tests/t.py"], ""), "src": folder_view([], ["src/app/a.py", "src/app/b.py"], "src")}
    env.core.module_map = FakeModules({**views, "src/app": folder_view([], ["src/app/a.py", "src/app/b.py"], "src/app")})
    env.map.show()
    assert (env.map.folder, env.titles()) == ("src/app", ["a.py", "b.py"])
    env.map.up()
    env.map.up()
    assert (env.map.folder, len(env.titles())) == ("", 2)  # asked for, it stays


@pytest.mark.timeout(60)
def test_a_click_on_a_link_lists_where_one_uses_the_other(tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "b.py").write_text("def made(): pass\n")
    (tmp_path / "a.py").write_text("import core.b\n\ncore.b.made()\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window.core.commands.run("graph.show_modules", folder="")
            app.wait_until(lambda: "Click a link" in window.mm_note.value, 10)
            shown = window._modules.map

            def click():
                (user, used), = shown.plan.links
                (link,) = window.mm_diagram.links_between(shown.card_id(user), shown.card_id(used))
                shown.link_clicked(link)

            window._post(click)
            app.wait_until(lambda: window.mm_uses_there.value, 5)
            assert window.mm_uses_said.value == "a.py uses core/ in 2 lines of 1 file. Most of all: made (1)"
            window._post(shown.hide_uses)
            app.wait_until(lambda: not window.mm_uses_there.value, 5)
            window._post(lambda: [shown.cell_clicked(row, column) for row in range(2) for column in range(3)])
            app.wait_until(lambda: window.mm_uses_there.value, 5)
            source = window.mm_uses_source
            (file,) = source.files()
            assert [source.label(source.child_at(file, at)) for at in range(source.child_count(file))] == ["1  import core.b", "3  core.b.made()"]
            window._post(lambda: source.activate(source.child_at(file, 1)))
            app.wait_until(lambda: window.current_file.value == "a.py", 5)
            window._post(lambda: window._modules.show("core"))
            app.wait_until(lambda: not window.mm_uses_there.value, 5)
    finally:
        window.close()
