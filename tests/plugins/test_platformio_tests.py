"""The tests of a PlatformIO project, read from the sources, and what a `pio test` run says of them, from its JSON report."""

import pytest

from candide.plugins.platformio_tests import results_of, suite_of, written_in

SOURCE = '''#include <unity.h>

// RUN_TEST(test_in_a_comment);
void test_two_and_two() {
  TEST_ASSERT_EQUAL(4, 2 + 2);
}

void test_wrong() {
  TEST_ASSERT_EQUAL(5, 2 + 2);
}

const char *s = "RUN_TEST(test_in_a_string);";

void helper() {
  RUN_TEST(test_two_and_two);
  RUN_TEST(test_wrong);
  RUN_TEST(test_not_there);
}
'''

REPORT = {"test_suites": [{"env_name": "pc", "test_name": "test_sum", "status": "ERRORED", "duration": 3.58, "test_cases": [
    {"name": "test_two_and_two", "status": "PASSED", "message": None, "stdout": "...", "duration": 0, "exception": None,
     "source": {"file": "test/test_sum/test_main.cpp", "line": 10}},
    {"name": "test_wrong", "status": "FAILED", "message": "Expected 5 Was 4. sums",
     "stdout": "test/test_sum/test_main.cpp:6:test_wrong:FAIL: Expected 5 Was 4. sums", "duration": 0, "exception": None,
     "source": {"file": "test/test_sum/test_main.cpp", "line": 6}},
    {"name": "pc:test_sum", "status": "ERRORED", "message": None, "stdout": None,
     "exception": "UnitTestError: Program received signal SIGHUP (Hangup)", "source": None},
]}]}


def written():
    return written_in("test/test_sum/test_main.cpp", SOURCE)


@pytest.fixture
def root(tmp_path):
    file = tmp_path / "test/test_sum/test_main.cpp"
    file.parent.mkdir(parents=True)
    file.write_text(SOURCE)
    return tmp_path


def test_the_tests_are_read_from_the_sources():
    found = {test.name: test for test in written()}
    assert list(found) == ["test_two_and_two", "test_wrong", "test_not_there"]  # not in comments, nor in strings
    assert found["test_two_and_two"].id == "test/test_sum/test_main.cpp::test_two_and_two"
    assert found["test_two_and_two"].suite == "test_sum"
    # at the line of the function when it is in the file, else at the line of RUN_TEST
    assert (found["test_two_and_two"].line, found["test_wrong"].line, found["test_not_there"].line) == (3, 7, 16)


@pytest.mark.parametrize("path, suite", [
    ("test/test_sum/test_main.cpp", "test_sum"),
    ("test/test_desktop/test_deep/test_main.cpp", "test_desktop/test_deep"),
    ("test/test_sum/extra/helper.cpp", "test_sum"),
    ("test/test_main.cpp", ""),
    ("test/helper/test_main.cpp", ""),
    ("src/test_sum/test_main.cpp", ""),
])
def test_the_suite_of_a_file(path, suite):
    assert suite_of(path) == suite


def test_what_a_run_says(root):
    found = {result.name: result for result in results_of(REPORT, "pc", written(), root)}
    # the last ERRORED case pio adds is left out: a case of the suite FAILED
    assert set(found) == {"test/test_sum/test_main.cpp::test_two_and_two", "test/test_sum/test_main.cpp::test_wrong"}
    passed = found["test/test_sum/test_main.cpp::test_two_and_two"]
    assert (passed.result, passed.message, passed.failed_at, passed.written_at) == ("OK", "", None, ("test/test_sum/test_main.cpp", 3))
    failed = found["test/test_sum/test_main.cpp::test_wrong"]
    assert failed.result == "FAIL" and failed.message == "Expected 5 Was 4. sums"
    assert failed.failed_at == ("test/test_sum/test_main.cpp", 5)  # the line of the check, from 0
    assert failed.written_at == ("test/test_sum/test_main.cpp", 7)
    assert "FAIL: Expected 5 Was 4. sums" in failed.output


def test_a_suite_that_crashed_is_kept_as_itself(root):
    report = {"test_suites": [{"env_name": "pc", "test_name": "test_sum", "status": "ERRORED", "duration": 1.0, "test_cases": [
        {"name": "test_two_and_two", "status": "PASSED", "message": None, "stdout": "", "duration": 0, "exception": None,
         "source": {"file": "test/test_sum/test_main.cpp", "line": 14}},
        {"name": "test_later", "status": "SKIPPED", "message": None, "stdout": None, "duration": 0, "exception": None,
         "source": {"file": "test/test_sum/test_main.cpp", "line": 16}},
        {"name": "pc:test_sum", "status": "ERRORED", "message": None, "stdout": None,
         "exception": "UnitTestError: Program received signal SIGHUP (Hangup)", "source": None},
    ]}]}
    found = {result.name: result for result in results_of(report, "pc", written(), root)}
    assert set(found) == {"test/test_sum/test_main.cpp::test_two_and_two", "test/test_sum/test_main.cpp::test_later", "test_sum"}
    assert found["test/test_sum/test_main.cpp::test_later"].result == "SKIP"
    suite = found["test_sum"]  # no case FAILED: the program itself is what failed
    assert suite.result == "ERROR" and "SIGHUP" in suite.message and suite.failed_at is None


def test_the_suites_of_other_environments_are_left_out(root):
    report = {"test_suites": [
        {"env_name": "uno", "test_name": "test_sum", "status": "SKIPPED", "duration": 0, "test_cases": []},
        *REPORT["test_suites"],
    ]}
    found = results_of(report, "pc", written(), root)
    assert {result.name for result in found} == {"test/test_sum/test_main.cpp::test_two_and_two", "test/test_sum/test_main.cpp::test_wrong"}


@pytest.mark.parametrize("report", [[], "no", None, {"test_suites": {}}, {"test_suites": [{"env_name": "pc"}]}, {"test_suites": [42]}])
def test_a_report_of_another_shape_gives_nothing(report, root):
    assert results_of(report, "pc", written(), root) == []


def test_a_place_in_a_file_that_is_not_there_is_not_kept(tmp_path):
    case = {"name": "test_wrong", "status": "FAILED", "message": "no", "stdout": "", "duration": 0, "exception": None,
            "source": {"file": "test/test_sum/test_main.cpp", "line": 6}}
    report = {"test_suites": [{"env_name": "pc", "test_name": "test_sum", "status": "FAILED", "duration": 1, "test_cases": [case]}]}
    (result,) = results_of(report, "pc", [], tmp_path)  # no such file below tmp_path, and no test read
    assert result.name == "test/test_sum/test_main.cpp::test_wrong"
    assert (result.result, result.failed_at, result.written_at) == ("FAIL", None, None)


def test_a_case_not_read_from_the_sources_is_still_told(root):
    case = {"name": "test_extra", "status": "FAILED", "message": "no", "stdout": "", "duration": 0, "exception": None,
            "source": {"file": "test/test_sum/test_main.cpp", "line": 9}}
    report = {"test_suites": [{"env_name": "pc", "test_name": "test_sum", "status": "FAILED", "duration": 1, "test_cases": [case]}]}
    (result,) = results_of(report, "pc", written(), root)
    assert result.name == "test/test_sum/test_main.cpp::test_extra"
    assert result.failed_at == ("test/test_sum/test_main.cpp", 8)
    assert result.written_at == ("test/test_sum/test_main.cpp", 8)  # the best known: where the report places it


@pytest.mark.parametrize("above, inside, kept", [("PASSED", "PASSED", "OK"), ("FAILED", "PASSED", "FAIL"), ("PASSED", "FAILED", "FAIL")])
def test_a_test_run_with_the_folder_above_too_is_told_once(tmp_path, above, inside, kept):
    path = "test/test_a/test_b/b.cpp"
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_text("void test_x() {\n}\nint main() { RUN_TEST(test_x); }\n")
    suites = [
        {"env_name": "pc", "test_name": name, "status": status, "test_cases": [{"name": "test_x", "status": status, "source": {"file": path, "line": 3}}]}
        for name, status in (("test_a", above), ("test_a/test_b", inside))
    ]
    (result,) = results_of({"test_suites": suites}, "pc", written_in(path, (tmp_path / path).read_text()), tmp_path)
    assert (result.name, result.result) == (f"{path}::test_x", kept)
