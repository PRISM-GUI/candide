"""A failed test in the window: the right click that offers the commit which broke it, on a real repository."""

import json

import prism

import git_help
from candide.app import build_window
from candide.core.breaking_commit import Commit, Found
from candide.core.core import open_workspace
from candide.plugins import breaking_commit
from candide.plugins.build_model import BuildModel, Test, TestResult
from candide.ui.meson_tests import as_tests
from candide.ui.tests_panel import BROKE

SUITE = "from helper import check\n\n\ndef test_good():\n    pass\n\n\ndef test_bad():\n    check()\n"
HELPER = "def check():\n    x = 1\n    assert x == 2\n"


def _repository(tmp_path):
    """A trusted repository whose last commit holds a test that fails; and the sha of that commit."""
    root = git_help.made(tmp_path)
    (root / "test_a.py").write_text(SUITE, encoding="utf-8")
    (root / "helper.py").write_text(HELPER, encoding="utf-8")
    return root, git_help.commit(root, "the test")


def _opened(root):
    """The core of `root`, with the plugin even when the installed metadata does not name it yet."""
    core = open_workspace(root)
    if core.breaking is None:
        breaking_commit.activate(core)
    return core


def _row(window, label):
    source = window.tests_source
    file = source.root_at(0)
    rows = [source.child_at(file, index) for index in range(source.child_count(file))]
    return next(row for row in rows if source.label(row) == label)


def test_the_label_is_there_for_a_failed_test_and_not_for_a_passed_one(tmp_path):
    root, _sha = _repository(tmp_path)
    window = build_window(_opened(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._run_chosen("Run All Tests"))
            app.wait_until(lambda: window.tests_summary.value == "1 failed, 1 passed" and window.tests_idle.value, 30)
            window._post(lambda: setattr(window.tests_rows, "selected", _row(window, "test_bad")))
            app.wait_until(lambda: BROKE in window._tests._menu(), 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _row(window, "test_good")))
            app.wait_until(lambda: BROKE not in window._tests._menu(), 10)
    finally:
        window.close()


def _any_row(window, label):
    """The row that shows `label`, be it a file of tests, a suite or a test of a build."""
    source = window.tests_source
    roots = [source.root_at(index) for index in range(source.root_count())]
    below = [source.child_at(root, index) for root in roots for index in range(source.child_count(root))]
    return next(row for row in (*roots, *below) if source.label(row) == label)


def _as_a_build(window, model):
    """The panel shows `model` as the active build folder's, as a build of the project would have made it."""
    tests = window._tests
    tests._model, tests._build_tests = model, as_tests(model, {}, window.core.workspace.root)
    tests.refresh()


def _with_two_tests(root):
    """What Meson says of a build folder of two tests, the second of which failed."""
    return BuildModel(
        folder=root / "builddir",
        tests=(Test("good"), Test("bad")),
        results=(TestResult("good", "OK", 0.1), TestResult("bad", "FAIL", 0.1)),
    )


def test_the_label_is_there_for_a_failed_test_of_meson_cargo_and_go_and_not_for_make(tmp_path):
    root = git_help.made(tmp_path, meson_build="project('demo', 'c')\n")
    core = _opened(root)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: window._git.git is not None, 10)
            window._post(lambda: _as_a_build(window, _with_two_tests(root)))
            app.wait_until(lambda: window.tests_source.root_count() == 2, 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _any_row(window, "bad")))
            app.wait_until(lambda: BROKE in window._tests._menu(), 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _any_row(window, "good")))
            app.wait_until(lambda: BROKE not in window._tests._menu(), 10)
            for system in ("cargo", "go"):
                window._post(lambda system=system: (setattr(window._tests, "_system", system), window._tests.refresh()))
                app.wait_until(lambda: window.tests_source.root_count() == 2, 10)
                window._post(lambda: setattr(window.tests_rows, "selected", _any_row(window, "bad")))
                app.wait_until(lambda: BROKE in window._tests._menu(), 10)
            window._post(lambda: (setattr(window._tests, "_system", "make"), window._tests.refresh()))
            app.wait_until(lambda: window.tests_source.root_count() == 2, 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _any_row(window, "bad")))
            app.wait_until(lambda: BROKE not in window._tests._menu(), 10)
    finally:
        window.close()


def test_the_offer_shows_the_commit_that_broke_the_test(tmp_path, monkeypatch):
    root, sha = _repository(tmp_path)
    core = _opened(root)
    window = build_window(core)
    said = f"{sha[:8]} of 2026-01-02 broke it: the test"
    found = Found((Commit(sha, "2026-01-02", "the test"),), None, 4, said)
    monkeypatch.setattr(core.breaking, "_search", lambda *_args: found)
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: window.git_branch.value, 10)  # git read the history: the panel can show a commit
            window._post(lambda: window._run_chosen("Run All Tests"))
            app.wait_until(lambda: window.tests_summary.value == "1 failed, 1 passed" and window.tests_idle.value, 30)
            window._post(lambda: setattr(window.tests_rows, "selected", _row(window, "test_bad")))
            window._post(lambda: window._tests._chosen(BROKE))
            app.wait_until(lambda: window.of_text.value == f"test_bad: {said}", 30)
            window.of_yes.value += 1
            app.wait_until(lambda: window.log_query.value == sha[:12], 20)
            assert window.git_kind.value == 1 and ("git" in window.layout.shown or window.layout.auto_open == "git")
    finally:
        window.close()


def _row_of(window, id: str):
    """The row the panel shows for the test `id`, at whatever depth the files and the groups put it."""
    source = window.tests_source
    waiting = [source.root_at(index) for index in range(source.root_count())]
    while waiting:
        row = waiting.pop(0)
        if source.key_of(row) == id:
            return row
        waiting += [source.child_at(row, index) for index in range(source.child_count(row))]
    raise LookupError(f"no row for {id}")


def _node_tests(root):
    """What Node's plugin says of a package whose `test` is `node --test`: the script as a whole, and one test of it, both of
    which failed."""
    return BuildModel(
        folder=root,
        tests=(Test("package.json::test", path="package.json"), Test("test/a.test.mjs::one", path="test/a.test.mjs")),
        results=(TestResult("package.json::test", "FAIL", 0.1), TestResult("test/a.test.mjs::one", "FAIL", 0.1)),
    )


def test_the_label_is_there_for_a_failed_test_of_node_and_not_for_the_script_as_a_whole(tmp_path):
    root = git_help.made(tmp_path, package_json=json.dumps({"scripts": {"test": "node --test"}}))
    window = build_window(_opened(root))
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: window._git.git is not None, 10)
            app.wait_until(lambda: window.core.commands.run("node.model").targets, 10)  # Node was asked: it tells again no more
            window._post(lambda: (setattr(window._tests, "_system", "node"), _as_a_build(window, _node_tests(root))))
            app.wait_until(lambda: window.tests_source.root_count() == 2, 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _row_of(window, "test/a.test.mjs::one")))
            app.wait_until(lambda: BROKE in window._tests._menu(), 10)
            window._post(lambda: setattr(window.tests_rows, "selected", _row_of(window, "package.json::test")))
            app.wait_until(lambda: BROKE not in window._tests._menu(), 10)
    finally:
        window.close()
