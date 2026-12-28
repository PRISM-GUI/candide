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
    ([("fmt:tests", "boolean", False), ("WITH_LATEST", "boolean", False), ("CUDA_TEST", "boolean", False)], None),
    ([("gmock_build_tests", "boolean", False), ("BUILD_TESTING", "boolean", False)], ("BUILD_TESTING", "true")),
    ([("gtest_build_samples", "boolean", False), ("gtest_build_tests", "boolean", False)], ("gtest_build_tests", "true")),
    ([("with_tests", "boolean", True), ("test_data", "string", "")], None),
    ([], None),
], ids=["with", "feature", "cmake", "named", "of libraries", "the project's first", "of a part", "on", "none"])
def test_the_option_that_says_to_build_the_tests(options, said):
    assert option_of(_model(*options), "/p/demo") == said


def test_an_option_that_the_project_does_not_declare_is_of_a_library():
    model = _model(("ENABLE_TESTING", "boolean", False), ("DEMO_ENABLE_TESTS", "boolean", False))
    assert option_of(model, "/p/demo", lambda name: name.startswith("DEMO")) == ("DEMO_ENABLE_TESTS", "true")
    assert option_of(model, "/p/demo", lambda name: False) is None
    assert option_of(_model(("BUILD_TESTING", "boolean", False)), "/p/demo", lambda name: False) == ("BUILD_TESTING", "true")


def test_an_option_of_some_tests_only_is_not_offered_beside_other_tests():
    off = ("JSON_BuildTests", "boolean", False)
    assert option_of(_model(off), "/p/demo", lambda name: False) is None  # a library's
    assert option_of(_model(off, tests=(Test("a", path="build/_deps/fmt-src/test/CMakeLists.txt"),)), "/p/demo") is None


def test_the_tests_of_a_library_are_not_the_projects_own():
    off = ("with_tests", "boolean", False)
    library = Target("stduuid", "executable", "1", ("subprojects/stduuid/test",), part="stduuid")
    own = Target("check", "executable", "2", ("check",))
    of_library, of_project = Test("all", command=("/p/build/subprojects/stduuid/test",)), Test("mine", command=("/p/build/check",))
    assert option_of(_model(off, tests=(of_library,), targets=(library, own)), "demo") == ("with_tests", "true")
    assert option_of(_model(off, tests=(of_library, of_project), targets=(library, own)), "demo") is None
    assert option_of(_model(off, tests=(Test("a script"),)), "demo") is None
    assert option_of(_model(off, tests=(Test("a", path="build/_deps/fmt-src/test/CMakeLists.txt"),)), "demo") == ("with_tests", "true")


def test_an_option_left_to_what_is_there_is_offered_when_there_are_no_tests():
    told = Option("tests", "user", "combo", "auto", ("enabled", "disabled", "auto"))  # by Meson
    assert option_of(BuildModel(FOLDER, options=(told,)), "/p/demo") == ("tests", "enabled")
    assert option_of(_model(("tests", "feature", "auto"), ("docs", "feature", "auto")), "/p/demo") == ("tests", "enabled")
