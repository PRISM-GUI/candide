import pathlib

import pytest

from candide.plugins.build_model import BuildModel, Option, Target, Test
from candide.plugins.tests_left_out import tests_option as option_of

FOLDER = pathlib.Path("/p/build")


def _model(*options, tests=(), targets=()):
    return BuildModel(FOLDER, tests=tests, targets=targets, options=tuple(Option(name, "user", kind, value) for name, kind, value in options))


@pytest.mark.parametrize(("options", "said"), [
    ([("with_tests", "boolean", False), ("with_torture_tests", "boolean", False), ("with_benchmarks", "boolean", False)], ("with_tests", "true")),
    ([("tests", "feature", "disabled")], ("tests", "enabled")),
    ([("BUILD_TESTING", "boolean", False), ("DOCTEST_WITH_TESTS", "boolean", False)], ("BUILD_TESTING", "true")),
    ([("DEMO_BuildTests", "boolean", False)], ("DEMO_BuildTests", "true")),
    ([("JSON_BuildTests", "boolean", False), ("fmt:tests", "boolean", False)], None),
    ([("with_tests", "boolean", True), ("test_data", "string", "")], None),
    ([], None),
], ids=["with", "feature", "cmake", "named", "of libraries", "on", "none"])
def test_the_option_that_says_to_build_the_tests(options, said):
    assert option_of(_model(*options), "/p/demo") == said


def test_the_tests_of_a_library_are_not_the_projects_own():
    off = ("with_tests", "boolean", False)
    library = Target("stduuid", "executable", "1", ("subprojects/stduuid/test",), part="stduuid")
    own = Target("check", "executable", "2", ("check",))
    of_library, of_project = Test("all", command=("/p/build/subprojects/stduuid/test",)), Test("mine", command=("/p/build/check",))
    assert option_of(_model(off, tests=(of_library,), targets=(library, own)), "demo") == ("with_tests", "true")
    assert option_of(_model(off, tests=(of_library, of_project), targets=(library, own)), "demo") is None
    assert option_of(_model(off, tests=(Test("a script"),)), "demo") is None
    assert option_of(_model(off, tests=(Test("a", path="build/_deps/fmt-src/test/CMakeLists.txt"),)), "demo") == ("with_tests", "true")
