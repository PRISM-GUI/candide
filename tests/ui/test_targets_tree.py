import pathlib

from candide.plugins.build_model import BuildModel, Target
from candide.ui.targets_tree import BUILD, COPY, DEBUG, LINKS, RUN, SHOW, TargetsTree

ROOT = pathlib.Path("/p")
HERE = "/p/meson.build"
TARGETS = (
    Target("docs", "custom", "1", (), declared=HERE),
    Target("core", "static library", "2", ("libcore.a",), declared=HERE, line=3, sources=("/p/src/core.cpp", "/p/main.cpp")),
    Target("Zip", "executable", "3", ("Zip",), declared=HERE),
    Target("app", "executable", "4", ("app",), declared=HERE),
    Target("fmt", "static library", "5", ("libfmt.a",), declared="/p/subprojects/fmt/meson.build", part="fmt"),
)


def _tree(targets=TARGETS):
    tree, told = TargetsTree(), []
    tree.choose, tree.open = lambda label, target: told.append((label, target.name)), lambda path: told.append(path)
    tree.show(BuildModel(ROOT / "b", targets=targets), ROOT)
    return tree, told


def _tops(tree):
    return {tree.label(node): node for node in map(tree.root_at, range(tree.root_count()))}


def test_programs_come_first_and_what_was_fetched_last():
    tree, _ = _tree()
    assert list(_tops(tree)) == ["app", "Zip", "core", "docs", "fmt"]
    fmt = _tops(tree)["fmt"]
    assert tree.note(fmt) == "a library kept in the project" and tree.label(tree.child_at(fmt, 0)) == "fmt" and tree.menu(fmt) is None


def test_a_target_has_its_sources():
    tree, told = _tree()
    core = _tops(tree)["core"]
    sources = [tree.child_at(core, index) for index in range(tree.child_count(core))]
    assert [(tree.label(each), tree.note(each)) for each in sources] == [("core.cpp", "src"), ("main.cpp", "")]
    tree.activate(sources[0])
    assert told == ["/p/src/core.cpp"] and tree.menu(sources[0]) is None and tree.actions(sources[0]) is None


def test_what_one_does_with_a_target():
    tree, told = _tree()
    app, core = _tops(tree)["app"], _tops(tree)["core"]
    assert tree.menu(app) == [BUILD, RUN, DEBUG, SHOW, LINKS, COPY] and tree.menu(core) == [BUILD, SHOW, LINKS, COPY] and tree.menu(None) is None
    assert len(tree.actions(app)) == 3 and len(tree.actions(core)) == 1
    tree.activate(core)
    tree.run_action(app, 1)
    assert told == [(BUILD, "core"), (RUN, "app")]


def test_scripts_run_and_keep_their_order():
    tree, told = _tree((Target("test", "script", "1", (), command=("npm", "run", "test")), Target("build", "script", "2", (), command=("npm", "run", "build"))))
    assert list(_tops(tree)) == ["test", "build"]
    tree.activate(tree.root_at(1))
    assert told == [(RUN, "build")] and SHOW not in tree.menu(tree.root_at(1))


def test_a_node_keeps_its_number_when_the_build_is_read_again():
    tree, _ = _tree()
    before = _tops(tree)
    tree.show(BuildModel(ROOT / "b", targets=TARGETS[1:]), ROOT)
    after = _tops(tree)
    assert {name: before[name] for name in after} == after
    assert tree.label(before["docs"]) and tree.child_count(before["docs"]) == 0  # one the tree still asks about


def test_a_benchmark_is_run_not_debugged():
    tree, _ = _tree([Target("BenchmarkJoin (geo)", "benchmark", "1", (), command=("go", "test"))])
    [text] = [str(tree.menu(node)) for node in _tops(tree).values()]
    assert RUN in text and DEBUG not in text
