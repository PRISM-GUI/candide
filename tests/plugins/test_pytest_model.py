import pathlib

import pytest

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.pytest_model import (
    section_of,
    Test, at_line, counts, fact_of, from_facts, parts, problems, records, reported, under, without_gone, written_at,
)

ROOT = pathlib.Path("/project")


def _test(id, result="OK", **more):
    return Test(id, id.partition("::")[0], more.pop("line", 0), result, **more)


def test_an_id_is_split_into_its_levels():
    assert parts("t/a.py::A::test_b[x::y]") == ["t/a.py", "t/a.py::A", "t/a.py::A::test_b", "t/a.py::A::test_b[x::y]"]
    assert parts("t/a[1].py::test_b") == ["t/a[1].py", "t/a[1].py::test_b"]
    assert parts("t/a.py") == ["t/a.py"]


def test_what_running_a_name_covers():
    assert under("t/a.py::test_b[1]", "t/a.py::test_b") and under("t/a.py::test_b", "t/a.py") and under("t/a.py::x", "t")
    assert not under("t/a.py::test_bc", "t/a.py::test_b")


def test_broken_lines_are_skipped():
    assert records(['{"kind": "end"}', '{"kind": "re', "", "3"]) == [{"kind": "end"}]


def test_a_record_of_a_kind_nobody_knows_is_passed_over():
    said = records(['{"kind": "lacks", "package": "pytest-django"}', '{"kind": "end"}'])
    assert said == [{"kind": "lacks", "package": "pytest-django"}, {"kind": "end"}]
    assert reported({}, said[0], ROOT) == {}


def test_a_test_found_again_keeps_its_result_at_its_new_line():
    known = {"a.py::test_b": _test("a.py::test_b", "FAIL", line=3)}
    found = reported(known, {"kind": "found", "tests": [["a.py::test_b", "/project/a.py", 8]]}, ROOT)
    assert found["a.py::test_b"].result == "FAIL" and found["a.py::test_b"].line == 8


def test_a_failure_is_placed_on_the_innermost_line_of_the_project():
    places = [["/project/a.py", 4], ["/project/lib.py", 9], ["/project/.venv/lib/site-packages/x.py", 1], ["/usr/x.py", 2]]
    record = {
        "kind": "result", "id": "a.py::test_b", "path": "/project/a.py", "line": 2, "result": "FAIL",
        "seconds": 0.5, "message": "assert 1 == 2", "places": places,
    }
    (test,) = reported({}, record, ROOT).values()
    assert test.failed_at == ("lib.py", 9)
    (problem,) = problems([test])["lib.py"]
    assert problem.location.range.start.line == 9 and problem.message == "test_b: assert 1 == 2"


def test_tests_that_fail_at_one_place_for_one_reason_are_one_problem():
    broken = {"message": "ImportError: no", "failed_at": ("pack.py", 3)}
    tests = [_test(f"a.py::test_{name}", "ERROR", **broken) for name in "bcd"] + [_test("a.py::test_e", "ERROR", message="other", failed_at=("pack.py", 3))]
    said = [each.message for each in problems(tests)["pack.py"]]
    assert said == ["test_b and 2 other tests: ImportError: no", "test_e: other"]
    assert problems(tests[:2])["pack.py"][0].message == "test_b and 1 other test: ImportError: no"


def test_a_problem_names_a_test_whose_parameter_holds_a_double_colon():
    (problem,) = problems([_test("a.py::test_b[x::y]", "FAIL", message="no")])["a.py"]
    assert problem.message == "test_b[x::y]: no"


def test_only_the_tests_asked_for_can_be_gone():
    known = {id: _test(id) for id in ("a.py::one", "a.py::two", "b.py::three")}
    assert set(without_gone(known, {"a.py::one"}, ["a.py"])) == {"a.py::one", "b.py::three"}
    assert set(without_gone(known, {"a.py::one"}, [])) == {"a.py::one"}


def test_saved_tests_come_back_and_a_strangers_do_not():
    test = _test("a.py::test_b", "FAIL", seconds=1.5, message="no", failed_at=("a.py", 7))
    fact = fact_of(test)
    assert from_facts([fact]) == {test.id: test}
    at = Location("a.py", Range(Position(0, 0), Position(0, 0)))
    others = [
        Fact("test", at, "pytest", None, "OK", 0.1, data)
        for data in (None, {"name": 3}, {"name": "--pdb", "message": ""}, {"name": "../x.py::t", "message": ""})
    ]
    assert from_facts(others) == {}
    outside = Fact("test", at, "pytest", None, "FAIL", 0.1, {**fact.data, "failed_at": ["../../etc/passwd", 1]})
    assert from_facts([outside])["a.py::test_b"].failed_at is None


def test_the_counts():
    assert counts([_test("a::b"), _test("a::c", "FAIL"), _test("a::d", ""), _test("a::e", "SKIP")]) == (
        "1 failed, 1 passed, 1 skipped, 1 not run"
    )
    assert counts([]) == ""


def test_the_test_at_a_line_is_the_one_above_with_all_its_parameters():
    tests = [_test("a.py::A::test_b[1]", line=3), _test("a.py::A::test_b[2]", line=3), _test("a.py::test_c", line=9)]
    assert at_line(tests, "a.py", 5) == "a.py::A::test_b"
    assert at_line(tests, "a.py", 30) == "a.py::test_c"
    assert at_line(tests, "a.py", 1) is None and at_line(tests, "b.py", 5) is None


_PRINTED = """=================================== FAILURES ===================================
__________________________________ test_bad ___________________________________

    def test_bad():
>       assert 1 == 2
E       assert 1 == 2
_____________________________ TestB.test_c[a-1] ______________________________
the other
_____________________________ ERROR at setup of test_s _____________________________
no fixture
=========================== short test summary info ============================
FAILED test_a.py::test_bad - assert 1 == 2""".splitlines()


def test_the_section_of_one_failed_test():
    assert section_of(_PRINTED, "test_a.py::test_bad").splitlines()[-1] == "E       assert 1 == 2"
    assert section_of(_PRINTED, "t/test_a.py::TestB::test_c[a-1]").splitlines()[1:] == ["the other"]
    assert section_of(_PRINTED, "test_a.py::test_s").splitlines()[1:] == ["no fixture"]
    assert section_of(_PRINTED, "test_a.py::test_gone") == ""


def test_two_failed_tests_of_one_name_are_not_told_apart():
    twice = _PRINTED[:-2] + _PRINTED[1:]
    assert section_of(twice, "test_a.py::test_bad") == ""


def test_a_parameter_whose_text_holds_a_double_colon_finds_its_section():
    printed = [line.replace("TestB.test_c[a-1]", "TestB.test_c[a::1]") for line in _PRINTED]
    assert section_of(printed, "t/test_a.py::TestB::test_c[a::1]").splitlines()[1:] == ["the other"]


_SOURCE = '''import pytest

class TestA:
    class TestB:
        @pytest.mark.slow
        @pytest.mark.fast
        async def test_c(self):
            def test_inside(): pass

    def helper(self): pass

def test_d(): pass
def other(): pass
'''


@pytest.mark.parametrize("line, id", [
    (4, "t.py::TestA::TestB::test_c"), (7, "t.py::TestA::TestB::test_c"), (11, "t.py::test_d"),
    (0, None), (2, None), (8, None), (9, None), (12, None), (40, None),
])  # fmt: skip
def test_a_test_is_found_in_the_text_from_its_first_decorator_to_its_last_line(line, id):
    assert written_at(_SOURCE, "t.py", line) == id


def test_a_text_that_does_not_parse_has_no_test():
    assert written_at("def test_a(:", "t.py", 0) is None and written_at("\0", "t.py", 0) is None
