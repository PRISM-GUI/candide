from candide.plugins.build_model import BuildModel
from candide.plugins.build_model import Test as BuildTest
from candide.plugins.pytest_model import Test
from candide.ui.meson_tests import suites_of
from candide.ui.tests_view import TestsTree, summary


def _test(id, result="OK", line=0, **more):
    return id, Test(id, id.partition("::")[0], line, result, **more)


def _tree(*tests, **options):
    tree = TestsTree()
    tree.show(dict(tests), **options)
    return tree


def _rows(tree, node=None):
    count = tree.root_count() if node is None else tree.child_count(node)
    at = tree.root_at if node is None else lambda index: tree.child_at(node, index)
    return {(tree.label(at(i)), tree.note(at(i)), tree.tone(at(i))): _rows(tree, at(i)) for i in range(count)}


TESTS = (
    _test("t/test_a.py::test_z", line=1, seconds=0.25),
    _test("t/test_a.py::B::test_c[1]", line=5),
    _test("t/test_a.py::B::test_c[2]", "FAIL", line=5, message="assert 1 == 2\nmore"),
    _test("test_d.py::test_e", ""),
)


def test_files_classes_tests_and_parameters_nest_with_the_worst_result_on_top():
    assert _rows(_tree(*TESTS)) == {
        ("test_a.py", "1 failed, 2 passed  t", "error"): {
            ("test_z", "0.2 s", "added"): {},
            ("B", "1 failed, 1 passed", "error"): {
                ("test_c", "1 failed, 1 passed", "error"): {
                    ("[1]", "", "added"): {}, ("[2]", "assert 1 == 2", "error"): {},
                }
            },
        },
        ("test_d.py", "", "muted"): {("test_e", "", "muted"): {}},
    }


def test_only_the_failed_ones():
    tree = _tree(*TESTS, failed_only=True)
    assert tree.root_count() == 1 and tree.child_count(tree.root_at(0)) == 1


def test_a_row_keeps_its_id_and_a_gone_one_asks_for_nothing():
    tree = _tree(*TESTS)
    node = tree.root_at(1)
    tree.show(dict(TESTS[:1]))
    assert (tree.child_count(node), tree.note(node), tree.test_of(node)) == (0, "", None)
    tree.show(dict(TESTS))
    assert tree.root_at(1) == node


def test_the_button_runs_the_row_and_a_double_click_opens_only_a_test():
    tree, ran, opened = _tree(*TESTS), [], []
    tree.run, tree.open = ran.append, opened.append
    file = tree.root_at(0)
    tree.run_action(file, 0)
    tree.activate(file)
    tree.activate(tree.child_at(file, 0))
    assert ran == ["t/test_a.py"] and [test.id for test in opened] == ["t/test_a.py::test_z"]


def test_the_clipboard_gets_every_failure_of_a_row():
    tree = _tree(*TESTS)
    assert tree.message_of(tree.root_at(0)) == "t/test_a.py::B::test_c[2]\nassert 1 == 2\nmore"


def test_flat_names_are_shown_whole_one_row_each():
    tree = TestsTree()
    tree.show({id: Test(id, "", result="OK") for id in ("b/c", "a::b")}, flat={"b/c", "a::b"})
    rows = [tree.root_at(index) for index in range(tree.root_count())]
    assert [tree.label(row) for row in rows] == ["a::b", "b/c"]
    assert [tree.note(row) for row in rows] == ["", ""] and not any(map(tree.has_children, rows))


def test_the_summary():
    assert summary([], "").startswith("Find") and summary([TESTS[0][1]], "Running") == "Running… 1 passed"
    assert summary([], "Looking for tests") == "Looking for tests…"


def test_the_tests_of_a_build_are_under_their_suites_the_others_after():
    tree, tests = TestsTree(), dict([_test("walk", "FAIL"), _test("add"), _test("run"), _test("zero")])
    suites = {"walk": "slow", "run": "slow", "zero": "fast/er"}
    tree.show(tests, flat=tests, suites=suites)
    assert _rows(tree) == {
        ("fast/er", "", "added"): {("zero", "", "added"): {}},
        ("slow", "1 failed, 1 passed", "error"): {("run", "", "added"): {}, ("walk", "", "error"): {}},
        ("add", "", "added"): {},
    }
    tree.show(tests, True, flat=tests, suites=suites)  # the failed ones alone: a suite still runs whole
    assert tree.names_of(tree.key_of(tree.root_at(0))) == ["walk", "run"] and tree.names_of("add") == ["add"]


def test_the_tests_of_a_build_and_those_of_files_show_together():
    tree, build = TestsTree(), dict([_test("t/run", ""), _test("walk")])
    tree.show({**build, **dict([_test("t/test_a.py::test_z")])}, flat=build, suites={"walk": "slow"})
    assert _rows(tree) == {
        ("slow", "", "added"): {("walk", "", "added"): {}}, ("t/run", "", "muted"): {},
        ("test_a.py", "t", "added"): {("test_z", "", "added"): {}},
    }


def test_suites_are_told_when_they_tell_tests_apart(tmp_path):
    def of(*tests):
        return suites_of(BuildModel(tmp_path, tests=tuple(BuildTest(name, suites) for name, suites in tests)))

    assert of(("a", ("net", "slow")), ("b", ())) == {"a": "net"} and of(("a", ("net",)), ("b", ("net",))) == {}
    (tmp_path / "meson-info").mkdir()  # Meson puts the project before
    assert of(("a", ("p:net",)), ("b", ("p",))) == {"a": "net"} and of(("a", ("p",)), ("b", ("p",))) == {}
    assert of(("a", ("p:net",)), ("b", ("sub",))) == {"a": "p: net", "b": "sub"}


def test_two_proofs_of_modules_of_a_same_name_keep_their_files():
    tree = _tree(_test("prove fifo (rtl/a/fifo.vhd)"), _test("prove fifo (rtl/b/fifo.vhd)"), _test("rtl/test_fifo.py"))
    assert [tree.label(tree.root_at(at)) for at in range(3)] == ["prove fifo (rtl/a/fifo.vhd)", "prove fifo (rtl/b/fifo.vhd)", "test_fifo.py"]
