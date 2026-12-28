"""Where pytest runs when one Python cannot import the project's tests: pure, nothing is run."""

import time

import pytest

from candide.plugins.pytest_places import place_of, places, shared_out


@pytest.mark.parametrize(("id", "files", "packages", "projects", "found"), [
    (
        "bodhi",
        ["bodhi-client/tests/test_base.py", "bodhi-server/tests/test_base.py"],
        {"bodhi-client/tests", "bodhi-server/tests"},
        {"", "bodhi-client", "bodhi-server"},
        ("bodhi-client", "bodhi-server"),
    ),
    (
        "mock",
        ["mock/tests/test_base.py", "mock-core-configs/tests/test_base.py"],
        {"mock/tests", "mock-core-configs/tests"},
        {""},
        ("mock", "mock-core-configs"),
    ),
    (
        "copr",
        ["python/copr/test/test_base.py", "python/tests/test_base.py", "frontend/coprs_frontend/tests/test_base.py"],
        {"python/copr", "python/copr/test", "python/tests", "frontend/coprs_frontend/tests"},
        {"", "python"},
        ("frontend/coprs_frontend", "python"),
    ),
    (
        "no __init__.py",
        ["a/test_base.py", "b/test_base.py"],
        set(),
        {""},
        ("a", "b"),
    ),
    (
        "one place for all",
        ["a/pkg_one/tests/test_base.py", "a/pkg_two/tests/test_base.py"],
        {"a/pkg_one/tests", "a/pkg_two/tests"},
        {"a"},
        (),
    ),
    (
        "no clash",
        ["tests/test_a.py", "tests/test_b.py", "test_c.py"],
        {"tests"},
        {""},
        (),
    ),
    (
        "a place inside of another",
        ["a/tests/test_base.py", "a/b/tests/test_base.py"],
        {"a/tests", "a/b/tests"},
        {"", "a", "a/b"},
        ("a", "a/b"),
    ),
    (
        "folders of tests in a place, which need what is above them",
        ["a/tests/test_base.py", "a/tests/api/test_x.py", "a/tests/views/test_y.py", "b/tests/test_base.py"],
        {"a/tests", "b/tests"},
        {"", "b"},
        ("a", "b"),
    ),
    (
        "folders of tests in a place, with one name twice",
        ["a/tests/test_base.py", "a/tests/api/test_x.py", "a/tests/views/test_x.py", "b/tests/test_base.py"],
        {"a/tests", "b/tests"},
        {""},
        ("a", "a/tests/views", "b"),
    ),
    (
        "a file of tests named as a package",
        ["a/tests.py", "b/tests/test_base.py"],
        {"b/tests"},
        {""},
        ("a", "b"),
    ),
    (
        "a file at the top",
        ["test_top.py", "bodhi-client/tests/test_base.py", "bodhi-server/tests/test_base.py"],
        {"bodhi-client/tests", "bodhi-server/tests"},
        {"", "bodhi-client", "bodhi-server"},
        ("", "bodhi-client", "bodhi-server"),
    ),
])
def test_the_folders_pytest_runs_in_when_two_tests_share_a_name(id, files, packages, projects, found):
    assert places(files, packages, projects) == found


def test_fifty_thousand_files_are_looked_at_in_less_than_a_second():
    files = [f"p{index // 10}/tests/test_{index}.py" for index in range(50_000)]
    packages = {f"p{index}/tests" for index in range(5_000)}
    started = time.monotonic()
    found = places(files, packages, {""})
    assert time.monotonic() - started < 1.0
    assert len(found) == 5_000


@pytest.mark.parametrize(("path", "found"), [
    ("a/b/tests/test_x.py", "a/b"),
    ("a/b/tests", "a/b"),
    ("a/x.py", "a"),
    ("b/x.py", ""),
])
def test_the_place_that_runs_a_path(path, found):
    assert place_of(("a", "a/b"), path) == found


def test_a_place_that_is_the_opened_folder_takes_everything():
    assert place_of(("", "a"), "b/x.py") == ""


def test_without_a_chosen_one_every_place_runs_all_of_its_tests():
    assert shared_out(("a/b", "a/c", "d"), ()) == {"a/b": [], "a/c": [], "d": []}


def test_a_chosen_test_is_given_as_its_place_takes_it():
    assert shared_out(("a/b", "a/c", "d"), ["a/c/tests/test_y.py::test_x", "d/test_z.py"]) == {
        "a/c": ["tests/test_y.py::test_x"],
        "d": ["test_z.py"],
    }


def test_the_parameters_of_a_chosen_test_are_not_cut():
    assert shared_out(("a/b", "a/c"), ["a/b/tests/test_x.py::test_y[a::b/c]"]) == {"a/b": ["tests/test_x.py::test_y[a::b/c]"]}


def test_a_chosen_folder_above_places_runs_them_all_whole():
    assert shared_out(("a/b", "a/c", "a/d/e"), ["a/d"]) == {"a/d/e": []}


def test_a_chosen_folder_that_is_a_place_runs_it_whole():
    assert shared_out(("a/b", "a/c"), ["a/b"]) == {"a/b": []}


def test_a_place_that_runs_whole_takes_nothing_more():
    assert shared_out(("a/b", "a/c"), ["a/b/tests/test_x.py::test_y", "a/b"]) == {"a/b": []}


def test_a_chosen_folder_of_a_place_with_another_place_below_runs_both():
    assert shared_out(("a", "a/b/c"), ["a/b"]) == {"a": ["b"], "a/b/c": []}


def test_a_chosen_file_that_is_in_no_place_runs_from_the_opened_folder():
    assert shared_out(("a", "b"), ["a/test_x.py::test_y", "c/checks.py::test_z"]) == {"a": ["test_x.py::test_y"], "": ["c/checks.py::test_z"]}


def test_a_file_named_as_an_option_stays_a_file():
    assert shared_out(("a", "b"), ["a/-x.py"]) == {"a": ["./-x.py"]}


def test_folders_as_deep_as_the_disk_allows():
    deep = "/".join("d" * 2000)
    assert places([f"{deep}/test_a.py", "test_a.py"], set(), {""}) == ("", deep)


def test_a_chosen_test_at_the_top_keeps_its_name():
    assert shared_out(("", "d"), ["test_top.py::test_x"]) == {"": ["test_top.py::test_x"]}
