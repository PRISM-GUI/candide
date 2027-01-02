import pytest

from candide.core.build_progress import how_far, how_far_tests


@pytest.mark.parametrize(("lines", "said"), [
    (["[1/120] Compiling C++ object a.o", "[37/120] Linking b", "a warning"], ("37 of 120", 37 / 120)),
    (["[ 42%] Building CXX object x.o"], ("42 %", 0.42)),
    (["[189/189] Linking b", " 3/39 demo:sync              OK               0.14s"], ("3 of 39", 3 / 39)),
    (["  3/39 Test  #3: sync ..............   Passed    0.01 sec"], ("3 of 39", 3 / 39)),
    (["1/2 of the files", "3/4"], None),
    (["[1/2]", "arr[3/4] = 1", "[note] nothing"], None),
    ([], None),
    (["[3/0] odd"], None),
    (["[130/120] more than it said"], ("130 of 120", 1.0)),
])
def test_the_last_line_that_counts_says_how_far(lines, said):
    assert how_far(lines) == said


@pytest.mark.parametrize(("lines", "said"), [
    (["tests/test_a.py \x1b[32m.\x1b[0m\x1b[33m      [ 31%]\x1b[0m", "tests/test_b.py ..F  [ 40%]", "more"], ("40 %", 0.4)),
    (["tests/test_a.py::test_x PASSED                    [100%]"], ("100 %", 1.0)),
    (["a[12%] of", "==== 3 passed ===="], None),
])
def test_pytest_says_how_far_at_the_end_of_its_lines(lines, said):
    assert how_far_tests(lines) == said
