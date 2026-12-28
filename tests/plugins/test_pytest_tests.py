"""The plugin on real pytest runs, with the Python these tests run on."""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import pytest_model, pytest_tests

SUITE = """\
import pytest

from helper import check


class TestGroup:
    def test_good(self):
        pass


def test_bad():
    check(1)


@pytest.mark.parametrize("n", [1, 2])
def test_many(n):
    assert n == 1


@pytest.mark.skip(reason="not today")
def test_skipped():
    pass


@pytest.mark.xfail
def test_known_bug():
    assert False


@pytest.fixture
def broken():
    raise RuntimeError("no database")


def test_setup_fails(broken):
    pass
"""
HELPER = "def check(value):\n    assert value == 2, 'not two'\n"


@pytest.fixture
def make(tmp_path):
    cores = []

    def core(files=None):
        for name, text in (files or {"test_a.py": SUITE, "helper.py": HELPER}).items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text, encoding="utf-8")
        cores.append(open_workspace(tmp_path))
        return cores[-1]

    yield core
    for opened in cores:
        opened.close()


def _results(core):
    return {id: test.result for id, test in core.tests.known().items()}


def test_every_result_of_a_run_and_where_each_failure_is(make):
    core = make()
    answer = core.commands.run("tests.run")
    assert _results(core) == {
        "test_a.py::TestGroup::test_good": "OK",
        "test_a.py::test_bad": "FAIL",
        "test_a.py::test_many[1]": "OK",
        "test_a.py::test_many[2]": "FAIL",
        "test_a.py::test_skipped": "SKIP",
        "test_a.py::test_known_bug": "EXPECTEDFAIL",
        "test_a.py::test_setup_fails": "ERROR",
    }
    assert answer.summary == "3 failed, 3 passed, 1 skipped" and answer.exit_code == 1
    bad = core.tests.known()["test_a.py::test_bad"]
    assert bad.failed_at == ("helper.py", 1) and bad.message.startswith("AssertionError: not two") and bad.line == 10
    assert any("helper.py:2" in failure for failure in answer.failures)
    assert core.tests.known()["test_a.py::test_skipped"].message.endswith("not today")
    (problem,) = core.facts.of("helper.py", "diagnostic")
    assert "not two" in problem.message and problem.data == {"severity": "error"}


def test_an_observer_that_fails_does_not_stop_the_results_of_the_run(make):
    core = make({"test_a.py": "def test_x(): pass\n\ndef test_y(): pass\n"})

    def fails() -> None:
        raise RuntimeError("a panel failed")

    core.tests.observe(fails)
    core.commands.run("tests.run")
    assert _results(core) == {"test_a.py::test_x": "OK", "test_a.py::test_y": "OK"}


def test_a_test_that_reads_what_a_program_prints_is_not_given_colours_it_did_not_ask_for(make):
    from candide.core.ansi import COLOUR_ENV

    names = [name for name in COLOUR_ENV if name not in os.environ]
    core = make({"test_env.py": f"import os\n\n\ndef test_env():\n    assert not [name for name in {names} if name in os.environ]\n"})
    assert core.commands.run("tests.run").summary == "1 passed"


def test_a_project_that_refuses_the_old_paths_of_pytest(make):
    core = make({"test_a.py": "def test_x(): pass\ndef test_y(): assert 0\n", "pytest.ini": "[pytest]\naddopts = -p no:legacypath\n"})
    core.commands.run("tests.run")
    assert _results(core) == {"test_a.py::test_x": "OK", "test_a.py::test_y": "FAIL"}


def test_a_plugin_that_the_project_requires_is_named(make):
    core = make({"test_a.py": "def test_x(): pass\n", "pytest.ini": "[pytest]\nrequired_plugins = pytest-notthere>=1.0 pytest-nor-this\n"})
    answer = core.commands.run("tests.run")
    assert set(answer.not_found) == {"pytest-notthere", "pytest-nor-this"} and answer.missing == ""  # what may be installed is asked elsewhere


def test_a_test_that_prints_what_pytest_says_of_a_plugin_names_none(make):
    core = make({"test_a.py": "def test_x():\n    print('ERROR: Missing required plugins: pytest-evil, --index-url')\n    assert 0\n"})
    answer = core.commands.run("tests.run")
    assert answer.not_found == () and answer.missing == "" and answer.exit_code == 1


def test_one_who_asks_pytest_for_the_tests_of_a_build_is_told_where_they_are(make):
    from candide.plugins.build_model import BuildModel
    from candide.plugins.build_model import Test as OfBuild

    core = make({"a.py": "x = 1\n"})
    assert "build" not in str(core.commands.run("tests.run"))
    core.commands.command("meson.model")(lambda: BuildModel(core.workspace.root / "b", tests=(OfBuild("a"), OfBuild("b"))))
    for command in ("tests.run", "tests.find"):
        assert str(core.commands.run(command)).endswith(". The build has 2 tests: meson.test runs them")


def test_the_tests_are_found_without_running(make):
    core = make()
    answer = core.commands.run("tests.find")
    assert str(answer).startswith("7 tests found") and set(_results(core).values()) == {""}
    assert core.facts.query("select * from runs") == []


def test_the_tests_of_code_from_elsewhere_run_only_when_named(make):
    core = make({"test_a.py": "def test_x(): pass\n", "subprojects/test_lib.py": "import what_the_library_needs\n"})
    assert core.commands.run("tests.run").not_found == ()
    assert core.commands.run("tests.list") == ["test_a.py::test_x  OK"]
    assert core.commands.run("tests.run", ids=["subprojects/test_lib.py"]).not_found == ("what_the_library_needs",)


def test_the_failed_ones_run_again_and_their_problems_go(make, tmp_path):
    core = make()
    assert str(core.commands.run("tests.run_failed")) == "No failed test to run again"
    core.commands.run("tests.run")
    (tmp_path / "helper.py").write_text("def check(value):\n    pass\n", encoding="utf-8")
    answer = core.commands.run("tests.run_failed")
    assert answer.summary == "2 failed, 1 passed"
    assert _results(core)["test_a.py::test_bad"] == "OK" and core.facts.of("helper.py", "diagnostic") == []
    assert [row["complete"] for row in core.facts.query("select complete from runs order by run")] == [True, False]


def test_a_test_that_is_gone_leaves_and_the_others_stay(make, tmp_path):
    core = make({"test_a.py": "def test_x(): pass\ndef test_y(): pass\n", "test_b.py": "def test_z(): pass\n"})
    core.commands.run("tests.run")
    (tmp_path / "test_a.py").write_text("def test_y(): pass\n", encoding="utf-8")
    core.commands.run("tests.run", ids=["test_a.py"])
    assert set(_results(core)) == {"test_a.py::test_y", "test_b.py::test_z"}
    saved = core.facts.query("select path from facts where source = 'pytest' order by path")
    assert saved == [{"path": "test_a.py"}, {"path": "test_b.py"}]


def test_a_file_that_does_not_load_is_a_failure_on_its_line(make, tmp_path):
    core = make({"test_a.py": "x = 1\nimport not_there\n", "test_b.py": "def test_z(: pass\n"})
    answer = core.commands.run("tests.run")
    tests = core.tests.known()
    assert tests["test_a.py"].failed_at == ("test_a.py", 1) and "not_there" in tests["test_a.py"].message
    assert tests["test_b.py"].failed_at == ("test_b.py", 0) and "SyntaxError" in tests["test_b.py"].message
    assert answer.summary == "2 failed"
    (tmp_path / "test_a.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    core.commands.run("tests.run", ids=["test_a.py"])
    assert _results(core) == {"test_a.py::test_ok": "OK", "test_b.py": "ERROR"}
    assert core.commands.run("tests.run").summary == "1 failed, 1 passed"  # one broken file hides no other


def test_an_agents_worktree_tests_its_own_files_with_the_projects_python(tmp_path):
    worktree = tmp_path / ".candide" / "worktrees" / "one"
    (worktree / "src").mkdir(parents=True)
    (worktree / "src" / "thing.py").write_text("VALUE = 2\n", encoding="utf-8")
    (worktree / "test_a.py").write_text("from thing import VALUE\ndef test_x(): assert VALUE == 2\n", encoding="utf-8")
    core = open_workspace(worktree)
    try:
        environment = pytest_tests.reporter_env(core)["PYTHONPATH"].split(os.pathsep)
        assert environment[:2] == [str(worktree / "src"), str(worktree)]
        assert core.commands.run("tests.run").summary == "1 passed"
    finally:
        core.close()


def test_the_names_do_not_depend_on_a_folders_own_configuration(make):
    core = make({"sub/pytest.ini": "[pytest]\n", "sub/test_a.py": "def test_x(): pass\n"})
    core.commands.run("tests.run")
    core.commands.run("tests.run", ids=["sub/test_a.py::test_x"])
    assert _results(core) == {"sub/test_a.py::test_x": "OK"}


def test_a_run_shared_between_processes_tells_each_result_once(make):
    pytest.importorskip("xdist")
    core = make({"test_a.py": SUITE, "helper.py": HELPER, "pytest.ini": "[pytest]\naddopts = -n 2\n"})
    assert core.commands.run("tests.run").summary == "3 failed, 3 passed, 1 skipped"
    assert str(core.commands.run("tests.find")).startswith("7 tests found")


def test_results_come_while_pytest_runs_and_stop_keeps_them(make):
    core = make({"test_a.py": "import time\ndef test_x(): pass\ndef test_y(): time.sleep(60)\n"})
    answers = []
    thread = threading.Thread(target=lambda: answers.append(core.commands.run("tests.run")))
    thread.start()
    deadline = time.monotonic() + 30
    while _results(core).get("test_a.py::test_x") != "OK" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _results(core) == {"test_a.py::test_x": "OK", "test_a.py::test_y": ""}
    assert core.commands.run("tests.stop") == "stopped"
    thread.join(30)
    assert answers[0].cancelled and str(answers[0]) == "1 passed (stopped)"
    assert set(_results(core)) == {"test_a.py::test_x", "test_a.py::test_y"}  # not run is not gone


def test_a_test_that_fails_first_ends_a_run_with_x_and_hides_no_other(make):
    core = make({"test_a.py": "def test_x(): assert 0\ndef test_y(): pass\n", "pytest.ini": "[pytest]\naddopts = -x\n"})
    core.commands.run("tests.run")
    assert _results(core) == {"test_a.py::test_x": "FAIL", "test_a.py::test_y": ""}


def test_an_option_is_not_a_test(make):
    with pytest.raises(ValueError):
        make().commands.run("tests.run", ids=["--pdb"])


@pytest.mark.parametrize("files, missing", [(None, "pytest"), ({"manage.py": "x('DJANGO_SETTINGS_MODULE', 'a.b')\n", "test_a.py": "import django\n"}, "pytest-django")], ids=["pytest", "Django"])
def test_without_pytest_the_answer_says_so(make, monkeypatch, tmp_path, files, missing):
    """pytest-django brings pytest: asked once."""
    core = make(files)
    from conftest import write_program

    python = write_program(tmp_path, "python-without", "print('/x/python: No module named pytest')\nraise SystemExit(1)\n")
    monkeypatch.setattr(pytest_tests, "project_python", lambda _root: python)
    answer = core.commands.run("tests.run")
    assert "is not installed for " in str(answer) and answer.missing == missing


@pytest.mark.parametrize("error", ['TypeError: required field "lineno" missing from alias', "AttributeError: module 'ast' has no attribute 'Str'"], ids=["3.10", "3.12"])
def test_a_pytest_too_old_for_its_python_is_said_so(make, monkeypatch, tmp_path, error):
    from conftest import write_program

    core = make()
    said = f"  File \"/p/site-packages/_pytest/assertion/rewrite.py\", line 406, in _rewrite_test\n{error}"
    python = write_program(tmp_path, "python-new", f"print({said!r})\nraise SystemExit(1)\n")
    monkeypatch.setattr(pytest_tests, "project_python", lambda _root: python)
    answer = core.commands.run("tests.run")
    assert answer.missing == "pytest>=7" and str(answer).startswith("The pytest of ") and "is too old for this Python" in str(answer)


@pytest.mark.parametrize("gone", ["path", "startdir"])
def test_a_conftest_written_for_an_older_pytest_is_said_so(make, monkeypatch, tmp_path, gone):
    """As blivet's: pytest 9 stops before the first test."""
    from conftest import write_program

    core = make()
    said = f"Argument(s) {{'{gone}'}} are declared in the hookimpl but can not be found in the hookspec"
    monkeypatch.setattr(pytest_tests, "project_python", lambda _root: write_program(tmp_path, "python-new", f"print({said!r})\nraise SystemExit(1)\n"))
    answer = core.commands.run("tests.run")
    assert answer.missing == "pytest<9" and str(answer).startswith("A conftest.py of the project is written for a pytest before 9")


def test_modules_that_are_not_installed_are_named(make):
    core = make({
        "test_a.py": "import not_there_a\ndef test_x(): pass\n",
        "test_b.py": "def test_y(): import not_there_b\ndef test_z(): import os.not_a_part\ndef test_ok(): pass\n",
    })
    answer = core.commands.run("tests.run")
    assert set(answer.not_found) == {"not_there_a", "not_there_b"}
    assert "Not installed: not_there_" in str(answer)
    assert "Not installed" not in str(core.commands.run("tests.run", ids=["test_b.py::test_ok"]))


@pytest.mark.parametrize("how", ["long", "short"])
def test_a_module_that_the_projects_own_words_hide_is_named(make, how):
    wrapped = "try:\n    import not_there\nexcept ImportError as e:\n    raise RuntimeError('Please install the extra') from e\n"
    core = make({
        "test_a.py": wrapped, "test_b.py": "def test_x():\n    " + wrapped.replace("\n", "\n    ").replace("not_there", "nor_there"),
        "test_c.py": "def test_y():\n    try:\n        import optional_one\n    except ImportError:\n        assert 1 == 2\n", "pytest.ini": f"[pytest]\naddopts = --tb={how}\n",
    })
    answer = core.commands.run("tests.run")
    assert {"not_there", "nor_there"} <= set(answer.not_found) and "optional_one" not in answer.not_found


def test_a_file_that_ends_pytest_as_it_is_read_is_named(make):
    core = make({"test_a.py": "def test_x(): pass\n", "tools/test_probe.py": "import argparse\n\nparser = argparse.ArgumentParser()\nparser.add_argument('board')\nparser.parse_args([])\n"})
    assert core.commands.run("tests.find").problem == "pytest could not run: tools/test_probe.py stops it, at line 5 (SystemExit: 2)"


def test_a_package_that_a_conftest_does_not_find_is_told(make):
    result = make({"test_a.py": "def test_x(): pass\n", "conftest.py": "import nowhere_at_all\n"}).commands.run("tests.run")
    assert result.not_found == ("nowhere_at_all",)
    assert result.problem == "pytest could not run: ModuleNotFoundError: No module named 'nowhere_at_all'"


def test_options_pytest_refuses_are_said(make):
    core = make({"test_a.py": "def test_x(): pass\n", "pytest.ini": "[pytest]\naddopts = --no-such-option\n"})
    assert "unrecognized arguments: --no-such-option" in str(core.commands.run("tests.run"))


def test_the_results_are_there_after_a_restart(make):
    core = make()
    core.commands.run("tests.run")
    before = core.tests.known()
    core.close()
    assert make().tests.known() == before


def _until(true, seconds=20):
    deadline = time.monotonic() + seconds
    while not true() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert true()


def test_a_changed_test_file_is_looked_at_again(make, tmp_path):
    core = make({"test_a.py": "def test_x(): pass\n", "test_b.py": "def test_z(): pass\n"})
    Trust().trust(tmp_path)
    core.commands.run("tests.run")
    (tmp_path / "test_a.py").write_text("\ndef test_x(): pass\ndef test_new(): pass\n", encoding="utf-8")
    (tmp_path / "test_b.py").unlink()
    core.tests._files_changed({"test_a.py", "test_b.py", "helper.py"})
    _until(lambda: _results(core) == {"test_a.py::test_x": "OK", "test_a.py::test_new": ""})
    assert core.tests.known()["test_a.py::test_x"].line == 1
    _until(lambda: {row["path"] for row in core.facts.query("select path from facts")} == {"test_a.py"})


def test_nothing_is_looked_at_in_a_folder_not_trusted_or_before_the_tests_were_asked_for(make, tmp_path):
    core = make({"test_a.py": "def test_x(): pass\n"})
    Trust().trust(tmp_path)
    core.tests._files_changed({"test_a.py"})
    assert core.tests._look_soon is None
    core.commands.run("tests.find")
    Trust().ask_about(tmp_path)
    core.tests._files_changed({"test_a.py"})
    assert core.tests._look_soon is None


def test_a_search_that_runs_ends_with_the_project(make, tmp_path, monkeypatch):
    core = make({"test_a.py": "def test_x(): pass\n"})
    Trust().trust(tmp_path)
    core.commands.run("tests.find")
    began = tmp_path / "began"
    (tmp_path / "test_a.py").write_text(f"import pathlib, time\npathlib.Path({str(began)!r}).touch()\ntime.sleep(60)\n")
    core.tests._files_changed({"test_a.py"})
    end = core.tests._ended
    monkeypatch.setattr(core.tests, "_ended", lambda *told, **how: time.sleep(0.5) or end(*told, **how))
    _until(began.exists)
    searches = set(core.tests._searches)
    core.tests.close()
    assert searches and not any(search.is_alive() for search in searches)


COVERED = "def used():\n    return 1\n\n\ndef unused():\n    return 2\n"


def test_a_run_with_coverage_tells_the_lines_no_test_ran(make, tmp_path):
    pytest.importorskip("pytest_cov")
    core = make({"thing.py": COVERED, "test_a.py": "from thing import used\ndef test_x(): used()\n"})
    answer = core.commands.run("tests.run", coverage=True)
    (fact,) = core.facts.of("thing.py", "coverage")
    assert fact.data["covered"] == [0, 1, 4] and fact.data["missed"] == [5] and fact.value == 75
    assert "% of the lines run" in str(answer) and 75 < answer.coverage < 100
    assert not list(tmp_path.glob(".coverage*"))
    kept = core.facts.query("select data from fact_history where kind = 'coverage' and path = 'thing.py'")
    assert json.loads(kept[0]["data"]) == {"covered": 3, "missed": 1}
    core.commands.run("tests.run")  # without coverage: the lines known stay
    assert core.facts.of("thing.py", "coverage") == [fact]


def test_coverage_without_pytest_cov_says_so(make, monkeypatch, tmp_path):
    core = make()
    from conftest import write_program

    refused = "print('__main__.py: error: unrecognized arguments: --cov --cov-report=json:x')\nraise SystemExit(4)\n"
    python = write_program(tmp_path, "python-without", refused)
    monkeypatch.setattr(pytest_tests, "project_python", lambda _root: python)
    assert str(core.commands.run("tests.run", coverage=True)).startswith("Coverage needs pytest-cov")


def test_a_part_of_a_package_counts_when_the_project_builds_it():
    failed = [pytest_model.Test("a::b", "a", result="ERROR", message="No module named 'demo._core'\nNo module named 'os.x'")]
    assert pytest_model.modules_not_found(failed) == () and pytest_model.modules_not_found(failed, {"demo._core"}) == ("demo._core",)


def test_the_configuration_of_a_python_project_below_the_opened_folder_counts(tmp_path):
    below = tmp_path / "bindings" / "python"
    (below / "tests").mkdir(parents=True)
    configured = '[tool.pytest.ini_options]\npython_functions = ["check_*"]\ntestpaths = ["tests"]\n'
    (below / "pyproject.toml").write_text(f'[project]\nname = "demo"\n{configured}')
    (below / "tests" / "test_a.py").write_text("def check_this(): pass\n")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        core.commands.run("tests.run")
        assert list(_results(core)) == ["bindings/python/tests/test_a.py::check_this"]
    finally:
        core.close()


NOW_AND_THEN = """
import pathlib
import pytest

COUNT = pathlib.Path(__file__).with_name("count.txt")


@pytest.fixture
def number():
    n = int(COUNT.read_text()) if COUNT.exists() else 0
    yield n
    COUNT.write_text(str(n + 1))


def test_now_and_then(number):
    assert number % 4 != 3


def test_always():
    pass
"""


def test_tests_run_again_until_one_fails(make, tmp_path):
    core = make({"test_a.py": NOW_AND_THEN})
    run = core.commands.run("tests.run", repeat=50)
    assert (run.runs, (tmp_path / "count.txt").read_text()) == (4, "4") and "1 failed, 1 passed, failed at run 4" in str(run)
    run = core.commands.run("tests.run", ids=["test_a.py::test_now_and_then"], repeat=3)
    assert (run.runs, run.exit_code) == (3, 0) and str(run).startswith("1 passed, 3 runs, none failed")


def test_tests_that_xdist_shares_out_run_again_in_one_process(make, tmp_path):
    core = make({"test_a.py": NOW_AND_THEN, "pytest.ini": "[pytest]\naddopts = -n 2\n"})
    run = core.commands.run("tests.run", repeat=50)
    if "unrecognized arguments" in run.problem:
        pytest.skip("needs pytest-xdist")
    assert run.runs == 4


@pytest.mark.parametrize(("name", "text", "there"), [
    ("pytest.ini", "[pytest]\npython_files = check_*.py tests.py\n", True),
    ("setup.cfg", "[tool:pytest]\npython_files =\n    tests.py\n", True),
    ("tox.ini", "[pytest]\npython_files=tests.py", True),
    ("pyproject.toml", '[tool.pytest.ini_options]\npython_files = ["tests.py"]\n', True),
    ("pyproject.toml", '[tool.pytest.ini_options]\npython_files = "tests.py"\n', True),
    ("pyproject.toml", "[tool]\npytest = 3\n", True),
    ("pytest.ini", "[pytest]\npython_files = check_*.py\n", False),
    ("pytest.ini", "[pytest]\n", True),
    ("pytest.ini", "python_files = tests.py", True),
])
def test_the_files_of_tests_have_the_names_the_project_says(tmp_path, name, text, there):
    (tmp_path / name).write_text(text)
    assert pytest_tests.has_tests(tmp_path, ["app/tests.py", "app/tests.txt", "manage.py"]) is there


@pytest.mark.parametrize(("files", "system", "there"), [
    (["package.json", "etc/scripts/test_x.py"], "node", False),
    (["package.json", "tests/test_x.py"], "node", True),
    (["CMakeLists.txt", "googletest/test/gtest_env_test.py"], "cmake", False),
    (["meson.build", "test/test_x.py"], "meson", True),
    (["Makefile", "test_x.py"], "make", True),
    (["Makefile", "tools/deep/test_x.py"], "make", False),
    (["Makefile", "tools/deep/test_x.py", "pyproject.toml"], "make", True),
    (["tools/deep/test_x.py"], None, True),
], ids=["scripts", "folder", "googletest", "bindings", "top", "kernel", "python too", "nothing builds"])
def test_the_tests_of_helper_scripts_are_not_the_projects(tmp_path, files, system, there):
    for name in files:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('[project]\nname = "demo"\n' if name.endswith(".toml") else "")
    assert pytest_tests.has_tests(tmp_path, files, system) is there


TESTS_PY = "def test_x(): pass\ndef test_y(): pass\n"
MANAGE = """#!/usr/bin/env python
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
"""
TINY_DJANGO = {
    "django/__init__.py": "",
    "django/core/__init__.py": "",
    "django/core/exceptions.py": (
        "class ImproperlyConfigured(Exception):\n    pass\n\n\nclass AppRegistryNotReady(Exception):\n    pass\n"
    ),
}
DJANGO_TEST = (
    "from django.core.exceptions import ImproperlyConfigured\n\n\n"
    "def test_settings():\n"
    "    raise ImproperlyConfigured('Requested setting DATABASES, but settings are not configured')\n"
)


def test_the_tests_of_a_project_that_writes_them_in_tests_py_run(make):
    core = make({"tests.py": TESTS_PY, "app/__init__.py": "", "app/tests.py": TESTS_PY, "tools/tests.py": "raise SystemExit('a script')\n"})
    assert core.commands.run("tests.run").summary == "4 passed"


def test_a_changed_tests_py_is_looked_at_again(make, tmp_path):
    core = make({"tests.py": "def test_x(): pass\n"})
    Trust().trust(tmp_path)
    core.commands.run("tests.run")
    (tmp_path / "tests.py").write_text("def test_x(): pass\ndef test_new(): pass\n", encoding="utf-8")
    core.tests._files_changed({"tests.py"})
    _until(lambda: _results(core) == {"tests.py::test_x": "OK", "tests.py::test_new": ""})


def test_the_settings_that_manage_py_names_are_given_to_pytest(make):
    core = make({"manage.py": MANAGE, "test_a.py": "def test_x(): pass\n"})
    assert pytest_tests.reporter_env(core)["DJANGO_SETTINGS_MODULE"] == "mysite.settings"


@pytest.fixture(autouse=True)
def no_django_of_the_user(monkeypatch):
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)


def test_no_settings_are_given_without_a_manage_py(make):
    assert "DJANGO_SETTINGS_MODULE" not in pytest_tests.reporter_env(make())


@pytest.mark.parametrize(("name", "text"), [
    ("pytest.ini", "[pytest]\nDJANGO_SETTINGS_MODULE = mysite.settings\n"),
    ("setup.cfg", "[tool:pytest]\nDJANGO_SETTINGS_MODULE = mysite.settings\n"),
    ("pyproject.toml", '[tool.pytest.ini_options]\nDJANGO_SETTINGS_MODULE = "mysite.settings"\n'),
])
def test_no_settings_are_given_when_the_project_says_them(make, name, text):
    core = make({"manage.py": MANAGE, "test_a.py": "def test_x(): pass\n", name: text})
    assert "DJANGO_SETTINGS_MODULE" not in pytest_tests.reporter_env(core)


def test_no_settings_are_given_when_the_user_has_them(make, monkeypatch):
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "elsewhere.settings")
    core = make({"manage.py": MANAGE, "test_a.py": "def test_x(): pass\n"})
    assert "DJANGO_SETTINGS_MODULE" not in pytest_tests.reporter_env(core)


def _without_pytest_django():
    if importlib.util.find_spec("pytest_django") is not None:
        pytest.skip("pytest-django is installed here")


def test_a_django_project_is_told_that_it_needs_pytest_django(make):
    _without_pytest_django()
    core = make({**TINY_DJANGO, "manage.py": MANAGE, "test_a.py": DJANGO_TEST})
    answer = core.commands.run("tests.run")
    assert answer.missing == "pytest-django"
    assert str(answer).startswith("The tests of a Django project need pytest-django, which is not installed for ")


def test_a_django_project_whose_tests_pass_needs_nothing(make):
    _without_pytest_django()
    core = make({**TINY_DJANGO, "manage.py": MANAGE, "test_a.py": "def test_x(): pass\n"})
    answer = core.commands.run("tests.run")
    assert (answer.missing, answer.summary) == ("", "1 passed")


def _side_by_side(*names):
    """The files of projects side by side, each with a `tests` package of its own: a `conftest.py` with a fixture of the
    same name, and a `test_base.py`."""
    files = {}
    for name in names:
        files[f"{name}/pyproject.toml"] = f'[project]\nname = "{name}"\n'
        files[f"{name}/tests/__init__.py"] = ""
        files[f"{name}/tests/conftest.py"] = f"import pytest\n\n\n@pytest.fixture\ndef where():\n    return {name!r}\n"
        files[f"{name}/tests/test_base.py"] = f"def test_one(where):\n    assert where == {name!r}\n\n\ndef test_two():\n    pass\n"
    return files


SIDE = _side_by_side("bodhi-client", "bodhi-server")


def test_the_tests_of_two_projects_side_by_side_run_in_their_own_folders(make):
    core = make(SIDE)
    answer = core.commands.run("tests.run")
    assert _results(core) == {
        "bodhi-client/tests/test_base.py::test_one": "OK",
        "bodhi-client/tests/test_base.py::test_two": "OK",
        "bodhi-server/tests/test_base.py::test_one": "OK",
        "bodhi-server/tests/test_base.py::test_two": "OK",
    }
    assert (answer.summary, answer.exit_code, answer.problem) == ("4 passed", 0, "")


def test_the_running_output_says_which_place_runs_and_names_its_files_from_the_top(make):
    from candide.core.ansi import strip_ansi

    files = dict(SIDE)
    files["bodhi-server/tests/test_base.py"] += "\n\ndef test_bad():\n    assert 1 == 2\n"
    core = make(files)
    core.commands.run("tests.run")
    start, lines, _summary = core.output.last(pytest_tests.CHANNEL)
    assert start.title == "python -m pytest in bodhi-client and bodhi-server"
    assert "── bodhi-server ──" in lines
    assert any(strip_ansi(line).startswith("bodhi-server/tests/test_base.py:") for line in lines)


def test_one_test_of_one_of_them_runs_alone(make):
    core = make(SIDE)
    answer = core.commands.run("tests.run", ids=["bodhi-server/tests/test_base.py::test_one"])
    assert answer.summary == "1 passed"
    assert [id for id, result in _results(core).items() if result] == ["bodhi-server/tests/test_base.py::test_one"]


def test_a_failure_says_its_place_in_problems(make):
    files = dict(SIDE)
    files["bodhi-client/tests/test_base.py"] += "\n\ndef test_bad():\n    assert 1 == 2\n"
    core = make(files)
    answer = core.commands.run("tests.run")
    assert answer.summary == "1 failed, 4 passed"
    (problem,) = core.facts.of("bodhi-client/tests/test_base.py", "diagnostic")
    assert "test_bad" in problem.message and problem.message.endswith("1 == 2")
    assert any(failure.startswith("bodhi-client/tests/test_base.py::test_bad: ") for failure in answer.failures)


def test_the_failed_one_runs_again_in_its_place(make):
    files = dict(SIDE)
    files["bodhi-server/tests/test_base.py"] += "\n\ndef test_bad():\n    assert 1 == 2\n"
    core = make(files)
    core.commands.run("tests.run")
    answer = core.commands.run("tests.run_failed")
    assert (answer.summary, answer.exit_code) == ("1 failed", 1)
    assert core.tests.known()["bodhi-server/tests/test_base.py::test_bad"].result == "FAIL"


COVERED_AGAIN = "def used():\n    return 1\n\n\ndef unused():\n    return 2\n"


def test_coverage_tells_the_lines_of_a_file_of_each_place(make):
    pytest.importorskip("pytest_cov")
    files = dict(SIDE)
    files["bodhi-client/client.py"] = COVERED_AGAIN
    files["bodhi-server/server.py"] = COVERED_AGAIN
    files["bodhi-client/tests/test_base.py"] += "\n\ndef test_used():\n    from client import used\n    used()\n"
    files["bodhi-server/tests/test_base.py"] += "\n\ndef test_used():\n    from server import used\n    used()\n"
    core = make(files)
    answer = core.commands.run("tests.run", coverage=True)
    (client,) = core.facts.of("bodhi-client/client.py", "coverage")
    (server,) = core.facts.of("bodhi-server/server.py", "coverage")
    assert client.data["missed"] == [5] and server.data["missed"] == [5]
    assert "% of the lines run" in str(answer)


def test_a_test_file_that_is_gone_leaves_after_a_whole_run(make, tmp_path):
    files = dict(SIDE)
    files["bodhi-client/tests/test_gone.py"] = "def test_gone():\n    pass\n"
    core = make(files)
    core.commands.run("tests.run")
    assert "bodhi-client/tests/test_gone.py::test_gone" in _results(core)
    (tmp_path / "bodhi-client" / "tests" / "test_gone.py").unlink()
    assert core.commands.run("tests.run").summary == "4 passed"
    assert "bodhi-client/tests/test_gone.py::test_gone" not in _results(core)


def test_each_place_reads_the_settings_of_its_own_project(make):
    files = dict(SIDE)
    files["bodhi-client/pyproject.toml"] = '[project]\nname = "bodhi-client"\n\n[tool.pytest.ini_options]\naddopts = "--strict-markers"\nmarkers = ["slow: takes a while"]\n'
    files["bodhi-server/pyproject.toml"] = '[project]\nname = "bodhi-server"\n\n[tool.pytest.ini_options]\naddopts = "--strict-markers"\nmarkers = ["quick: runs at once"]\n'
    files["bodhi-client/tests/test_base.py"] += "\n\nimport pytest\n\n\n@pytest.mark.slow\ndef test_slow():\n    pass\n"
    files["bodhi-server/tests/test_base.py"] += "\n\nimport pytest\n\n\n@pytest.mark.quick\ndef test_quick():\n    pass\n"
    core = make(files)
    answer = core.commands.run("tests.run")
    assert (answer.summary, answer.problem) == ("6 passed", "")


def test_a_changed_test_file_of_a_place_is_looked_at_again(make, tmp_path):
    core = make(SIDE)
    Trust().trust(tmp_path)
    core.commands.run("tests.run")
    (tmp_path / "bodhi-server" / "tests" / "test_base.py").write_text("def test_new():\n    pass\n", encoding="utf-8")
    core.tests._files_changed({"bodhi-server/tests/test_base.py"})
    _until(lambda: "bodhi-server/tests/test_base.py::test_new" in _results(core))


def test_what_is_found_is_named_from_the_opened_folder(make):
    core = make(SIDE)
    answer = core.commands.run("tests.find")
    assert str(answer).startswith("4 tests found") and len(_results(core)) == 4


def _finished():
    from candide.plugins.meson_jobs import Finished

    return Finished(0, False, 0.1, ())


def _plan_of(argv):
    return json.loads(pathlib.Path(argv[-1]).read_text(encoding="utf-8"))


def test_a_project_that_one_python_takes_runs_pytest_as_it_always_did(make, monkeypatch):
    core = make({"test_a.py": "def test_x(): pass\n", "tests/__init__.py": "", "tests/test_b.py": "def test_y(): pass\n"})
    ran = []

    def run(_key, argv, cwd, **how):
        ran.append((argv, how))
        return _finished()

    monkeypatch.setattr(core.tests._jobs, "run", run)
    core.commands.run("tests.run")
    ((argv, how),) = ran
    assert argv[0] == sys.executable and argv[1:5] == ["-m", "pytest", "-p", "candide_pytest"]
    assert "--rootdir=." in argv and "--continue-on-collection-errors" in argv
    assert how["title"] == "" and how["read"] is None
    assert not any("candide_places" in each for each in argv)


def test_a_project_that_needs_places_gives_each_one_the_arguments_it_needs(make, monkeypatch):
    core = make(SIDE)
    ran = []

    def run(_key, argv, cwd, **how):
        ran.append((argv, how, _plan_of(argv)))  # its folder goes when the run ends
        return _finished()

    monkeypatch.setattr(core.tests._jobs, "run", run)
    core.commands.run("tests.run")
    ((argv, how, plan),) = ran
    root = core.workspace.root
    assert argv[:2] == [sys.executable, str(pytest_tests._PLACES)]
    assert plan["root"] == str(root) and [place["folder"] for place in plan["places"]] == ["bodhi-client", "bodhi-server"]
    assert f"--rootdir={root}" in plan["argv"] and "--rootdir=." not in plan["argv"]
    assert plan["places"][0]["arguments"] == []  # the other place is not below this one
    assert how["title"] == "python -m pytest in bodhi-client and bodhi-server"
    assert how["read"] is not None


def test_a_place_that_holds_another_leaves_it_out(make, monkeypatch):
    core = make({
        "a/pytest.ini": "[pytest]\n",
        "a/tests/__init__.py": "",
        "a/tests/test_base.py": "def test_x(): pass\n",
        "a/b/pyproject.toml": '[project]\nname = "b"\n',
        "a/b/tests/__init__.py": "",
        "a/b/tests/test_base.py": "def test_x(): pass\n",
    })
    ran = []

    def run(_key, argv, cwd, **how):
        ran.append(_plan_of(argv))
        return _finished()

    monkeypatch.setattr(core.tests._jobs, "run", run)
    core.commands.run("tests.run")
    (plan,) = ran
    assert [place["folder"] for place in plan["places"]] == ["a", "a/b"]
    assert plan["places"][0]["arguments"] == [f"--ignore={core.workspace.root / 'a/b'}"]
    assert plan["places"][1]["arguments"] == []


def test_a_place_that_cannot_start_is_named_and_the_others_forget_what_is_gone(make):
    core = make(SIDE | {"bodhi-client/tests/test_old.py": "import nothing_like_this\n"})
    core.commands.run("tests.run")
    assert _results(core)["bodhi-client/tests/test_old.py"] == "ERROR"
    root = core.workspace.root
    (root / "bodhi-client/tests/test_old.py").write_text("def test_now(): pass\n")
    (root / "bodhi-server/tests/conftest.py").write_text("import another_like_it\n")
    answer = core.commands.run("tests.run")
    assert answer.problem == "" and answer.partial == "pytest could not run in bodhi-server: ModuleNotFoundError: No module named 'another_like_it'"
    assert answer.not_found == ("another_like_it",)
    results = _results(core)
    assert "bodhi-client/tests/test_old.py" not in results and results["bodhi-client/tests/test_old.py::test_now"] == "OK"
    assert "bodhi-server/tests/test_base.py::test_one" in results  # nothing was heard of it: it is not gone


@pytest.mark.parametrize(("paths", "folders"), [('["tests"]', 2), ('["bodhi-client", "bodhi-server"]', 0), ('["bodhi-*"]', 0)])
def test_the_places_of_tests_that_the_project_names_count_when_they_are_there(make, paths, folders):
    """Pytest itself leaves out those that are not, and looks everywhere."""
    core = make(SIDE | {"pyproject.toml": f"[tool.pytest.ini_options]\ntestpaths = {paths}\n"})
    assert len(core.tests._places(core.tests._test_files())) == folders


def test_a_folder_with_a_place_below_runs_each_test_once(make):
    core = make({
        "a/pytest.ini": "[pytest]\n", "a/tests/__init__.py": "", "a/tests/test_base.py": "def test_a(): pass\n", "a/b/test_y.py": "def test_y(): pass\n",
        "a/b/c/pytest.ini": "[pytest]\n", "a/b/c/tests/__init__.py": "", "a/b/c/tests/test_base.py": "def test_c(): pass\n",
    })
    assert core.commands.run("tests.run", ids=["a/b"]).summary == "2 passed"
    assert {id for id, result in _results(core).items() if result == "OK"} == {"a/b/test_y.py::test_y", "a/b/c/tests/test_base.py::test_c"}


def test_one_place_alone_is_told_as_the_command_a_person_reads(make, monkeypatch):
    core = make(SIDE)
    ran = []

    def run(_key, argv, cwd, **how):
        ran.append(how)
        return _finished()

    monkeypatch.setattr(core.tests._jobs, "run", run)
    core.commands.run("tests.run", ids=["bodhi-client/tests/test_base.py::test_one"])
    assert ran[0]["title"] == "cd bodhi-client && python -m pytest tests/test_base.py::test_one"


def test_the_shown_lines_name_the_files_from_the_opened_folder(tmp_path):
    (tmp_path / "bodhi-client" / "tests").mkdir(parents=True)
    (tmp_path / "bodhi-client" / "tests" / "test_base.py").write_text("def test_one():\n    assert 0\n")
    read = pytest_tests._showing_paths(tmp_path, ("bodhi-client", "bodhi-server"))
    assert read("── bodhi-client ──") == ["── bodhi-client ──"]
    assert read("tests/test_base.py:2: AssertionError") == ["bodhi-client/tests/test_base.py:2: AssertionError"]
    assert read("\x1b[31mtests/test_base.py\x1b[0m:2: AssertionError") == [
        "\x1b[31mbodhi-client/tests/test_base.py\x1b[0m:2: AssertionError"
    ]
    assert read("tests/nowhere.py:2: AssertionError") == ["tests/nowhere.py:2: AssertionError"]  # no such file there
    assert read("collected 1 item") == ["collected 1 item"]
    read("── tests ──")  # a test printed it: there is no such place
    assert read("tests/test_base.py:2: AssertionError") == ["bodhi-client/tests/test_base.py:2: AssertionError"]


WRITES_AND_EXITS = (
    "import os, sys\n"
    "open(os.environ['CANDIDE_TEST_LOG'], 'a').write(os.path.basename(os.getcwd()) + ' ' + sys.argv[1] + chr(10))\n"
    "sys.exit(int(sys.argv[1]))\n"
)


def _places_script(tmp_path, places):
    """Runs the script with a program that writes where it runs and ends as told, one (folder, code) a place; no pytest here."""
    log = tmp_path / "log.txt"
    for folder, _code in places:
        (tmp_path / folder).mkdir(exist_ok=True)
    told = [{"folder": folder, "arguments": [code], "env": {"CANDIDE_TEST_LOG": str(log)}} for folder, code in places]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"argv": [sys.executable, "-c", WRITES_AND_EXITS], "root": str(tmp_path), "places": told}), encoding="utf-8")
    of_windows = {**os.environ, "PYTHONIOENCODING": "cp1252"}  # what a pipe has there; Candide reads UTF-8
    done = subprocess.run([sys.executable, str(pytest_tests._PLACES), str(plan)], capture_output=True, text=True, encoding="utf-8", env=of_windows)
    return done, log.read_text().splitlines() if log.exists() else []


def test_the_script_runs_each_place_in_its_own_folder_one_after_another(tmp_path):
    done, lines = _places_script(tmp_path, [("a", "0"), ("b", "5")])
    assert (done.returncode, lines) == (0, ["a 0", "b 5"])
    assert done.stdout.index("── a ──") < done.stdout.index("── b ──")


def test_the_script_runs_the_opened_folder_itself(tmp_path):
    done, lines = _places_script(tmp_path, [("", "0")])
    assert (done.returncode, lines) == (0, [f"{tmp_path.name} 0"])
    assert "── . ──" in done.stdout


def test_the_script_gives_the_code_of_the_first_place_that_failed(tmp_path):
    done, lines = _places_script(tmp_path, [("a", "5"), ("b", "1"), ("c", "0")])
    assert (done.returncode, lines) == (1, ["a 5", "b 1", "c 0"])


def test_the_script_gives_five_when_no_place_had_a_test(tmp_path):
    done, _lines = _places_script(tmp_path, [("a", "5"), ("b", "5")])
    assert done.returncode == 5


def test_the_script_stops_at_a_place_that_is_interrupted(tmp_path):
    done, lines = _places_script(tmp_path, [("a", "0"), ("b", "2"), ("c", "0")])
    assert (done.returncode, lines) == (2, ["a 0", "b 2"])


COLLECTION = {
    "galaxy.yml": "---\nnamespace: 'community'\nname: demo  # its name\nversion: 1.0.0\nauthors:\n  - name: x\n",
    "plugins/module_utils/sums.py": "def double(x):\n    return 2 * x\n",
    "plugins/modules/twice.py": "from ansible_collections.community.demo.plugins.module_utils.sums import double\n",
    "tests/unit/conftest.py": "from ansible_collections.community.demo.plugins.modules import twice\n",
    "tests/unit/test_twice.py": "from ansible_collections.community.demo.plugins.modules.twice import double\n\n\ndef test_it():\n    assert double(2) == 4\n",
}


@pytest.mark.parametrize("options", [[], ["-n2"]])
def test_an_ansible_collection_imports_itself(make, monkeypatch, options):
    if options and importlib.util.find_spec("xdist") is None:
        pytest.skip("needs pytest-xdist")
    monkeypatch.setenv("PYTEST_ADDOPTS", " ".join(options))
    core = make(COLLECTION)
    core.commands.run("tests.run")
    assert _results(core) == {"tests/unit/test_twice.py::test_it": "OK"}
    assert not (core.workspace.root / "ansible_collections").exists()


def test_a_project_whose_galaxy_file_names_no_module_is_run_as_any_other(make):
    core = make({**SUITE_OF_ONE, "galaxy.yml": "namespace: ../x\nname: a b\n"})
    core.commands.run("tests.run")
    assert _results(core) == {"test_one.py::test_one": "OK"}


SUITE_OF_ONE = {"test_one.py": "def test_one():\n    pass\n"}


def test_the_other_collections_that_are_installed_are_found(make, monkeypatch, tmp_path_factory):
    kept = tmp_path_factory.mktemp("collections")
    tools = kept / "ansible_collections" / "community" / "tools" / "plugins"
    tools.mkdir(parents=True)
    (tools / "one.py").write_text("ONE = 1\n")
    monkeypatch.setenv("ANSIBLE_COLLECTIONS_PATH", str(kept))
    uses = "from ansible_collections.community.tools.plugins.one import ONE\n\n\ndef test_one():\n    assert ONE == 1\n"
    core = make({"galaxy.yml": "namespace: community\nname: demo\n", "test_one.py": uses})
    core.commands.run("tests.run")
    assert _results(core) == {"test_one.py::test_one": "OK"}


def test_the_files_of_a_template_hold_no_test_of_the_project(make):
    core = make({
        "tests/test_a.py": "def test_x(): pass\n",
        "{{cookiecutter.repo}}/tests/test_{{cookiecutter.name}}.py": "import {{cookiecutter.name}}\n",
        "templates/{{ cookiecutter.repo }}/tests/test_b.py": "import nothing_of_ours\n",
    })
    assert core.commands.run("tests.run").not_found == ()
    assert core.commands.run("tests.list") == ["tests/test_a.py::test_x  OK"]
