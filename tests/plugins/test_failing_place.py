import pytest

from candide.plugins.failing_place import failing_place


@pytest.fixture
def root(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/t.cpp").write_text("")
    return tmp_path


@pytest.mark.parametrize(
    "output",
    [
        # doctest
        "===\n{root}/tests/t.cpp:3:\nTEST CASE:  adds\n\n{root}/tests/t.cpp:7: ERROR: CHECK( f() == 2 ) is NOT correct!\n  values: CHECK( 1 == 2 )\n{root}/tests/t.cpp:9: FATAL ERROR: REQUIRE( x ) is NOT correct!\n",
        "../tests/t.cpp(7): FATAL ERROR: REQUIRE( x ) is NOT correct!",
        # Catch2
        "-----\nadds\n-----\n{root}/tests/t.cpp:3\n.....\n\n{root}/tests/t.cpp:7: FAILED:\n  CHECK( f() == 2 )\n",
        # GoogleTest
        "[ RUN      ] T.Adds\n\x1b[31m{root}/tests/t.cpp:7: Failure\x1b[0m\nExpected equality of these values:\n",
        "../tests/t.cpp(7): error: Expected equality of these values:",
        # Boost.Test
        '../tests/t.cpp(7): error: in "adds": check f() == 2 has failed',
        # assert()
        "app: ../tests/t.cpp:7: int main(): Assertion `f() == 2' failed.\n",
        "Assertion failed: (f() == 2), function main, file ../tests/t.cpp, line 7.",
    ],
)
def test_where_each_framework_says_it_failed(root, output):
    assert failing_place(output.replace("{root}", str(root)), root / "build", root) == ("tests/t.cpp", 6)


@pytest.mark.parametrize("output", ["", "oh no", "../tests/t.cpp:7: note", "../tests/gone.cpp:7: Failure", "/usr/include/x.h:7: Failure", "../../x.cpp:7: Failure"])
def test_what_says_nothing_of_the_project(root, output):
    assert failing_place(output, root / "build", root) is None


def test_a_header_of_a_library_is_passed_over(root):
    assert failing_place("/usr/include/x.h:1: Failure\n../tests/t.cpp:7: Failure", root / "build", root) == ("tests/t.cpp", 6)
