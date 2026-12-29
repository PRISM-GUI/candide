import time

import pytest

from candide.plugins.build_model import TestResult
from candide.plugins.failing_place import every_failure, failing_place, what_failed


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
        # Qt Test
        "PASS   : T::initTestCase()\nFAIL!  : T::adds() Compared values are not the same\n   Actual   (f()): 1\n   Expected (2)  : 2\n   Loc: [../tests/t.cpp(7)]\n",
        # Unity, Check, Boost.UT, Criterion
        "../tests/t.cpp:3:test_other:PASS\n../tests/t.cpp:7:test_adds:FAIL: Expected 2 Was 1\n",
        "50%: Checks: 2, Failures: 1, Errors: 0\n../tests/t.cpp:7:F:Core:test_adds:0: Assertion 'f() == 2' failed\n",
        'Running "adds"...\n  ../tests/t.cpp:7:FAILED [1 == 2]\nFAILED\n',
        "[----] ../tests/t.cpp:7: Assertion Failed\n[----]\n[FAIL] suite::adds: (0.00s)\n",
        # GLib
        "ERROR:../tests/t.cpp:7:test_adds: assertion failed (f () == 2): (1 == 2)\nBail out! ERROR:../tests/t.cpp:9:x: assertion\n",
        # UBSan
        "../tests/t.cpp:7:14: runtime error: signed integer overflow: 1 + 2147483647\n",
        # Rust, now and before 1.73
        "thread 'adds' panicked at ../tests/t.cpp:7:5:\nassertion failed\n",
        "thread 'adds' (4242) panicked at ../tests/t.cpp:7:5:\nassertion failed\n",
        "thread 'adds' panicked at 'no', ../tests/t.cpp:7:5\n",
        # JavaScript: the first call of the project
        "AssertionError: 1 == 2\n    at check (/usr/lib/a.js:2:3)\n    at Object.<anonymous> ({root}/tests/t.cpp:7:14)\n    at {root}/tests/t.cpp:9:1\n",
        "Error: no\n    at async file://{root}/tests/t.cpp:7:14\n",
        # Fortran
        "At line 7 of file ../tests/t.cpp\nFortran runtime error: Index '4' of dimension 1 of array 'x' above upper bound of 3\n",
        # Python: the last call of the project
        'Traceback (most recent call last):\n  File "{root}/tests/t.cpp", line 3, in <module>\n    main()\n  File "{root}/tests/t.cpp", line 7, in main\n    run()\n  File "/usr/lib/python3/sub.py", line 9, in run\nValueError\n',
    ],
)
def test_where_each_framework_says_it_failed(root, output):
    assert failing_place(output.replace("{root}", str(root)), root / "build", root) == ("tests/t.cpp", 6)


@pytest.mark.parametrize("output", ["", "oh no", "../tests/t.cpp:7: note", "../tests/gone.cpp:7: Failure", "/usr/include/x.h:7: Failure", "../../x.cpp:7: Failure"])
def test_what_says_nothing_of_the_project(root, output):
    assert failing_place(output, root / "build", root) is None


def test_a_header_of_a_library_is_passed_over(root):
    assert failing_place("/usr/include/x.h:1: Failure\n../tests/t.cpp:7: Failure", root / "build", root) == ("tests/t.cpp", 6)


def test_a_long_output_is_read_fast(root):
    lines = ["thread '" * 20_000, "panicked at '" * 20_000, "[" + "-" * 200_000, "ERROR:" * 40_000, "a:" * 100_000, 'File "' * 40_000]
    started = time.process_time()
    assert failing_place("\n".join(lines), root / "build", root) is None
    assert time.process_time() - started < 3


@pytest.mark.parametrize(
    ("output", "said"),
    [
        ("../tests/t.cpp:7: ERROR: CHECK( f() == 2 ) is NOT correct!\n  values: CHECK( 1 == 2 )\n\n====\n", "CHECK( f() == 2 ) is NOT correct! values: CHECK( 1 == 2 )"),
        ("-----\nadds\n-----\n../tests/t.cpp:7: FAILED:\n  REQUIRE( f() == 2 )\nwith expansion:\n  1 == 2\n\n====\n", "REQUIRE( f() == 2 ) with expansion: 1 == 2"),
        ("../tests/t.cpp:7: Failure\nExpected equality of these values:\n  f()\n    Which is: 1\n  2\n\n[  FAILED  ] T.adds", "Expected equality of these values: f() Which is: 1 2"),
        ('../tests/t.cpp(7): error: in "adds": check f() == 2 has failed [1 != 2]\n../tests/t.cpp(9): error: in "adds": no\n', 'in "adds": check f() == 2 has failed [1 != 2]'),
        ("app: ../tests/t.cpp:7: int main(): Assertion `f() == 2' failed.\n", "Assertion `f() == 2' failed"),
        ("PASS   : T::a()\nFAIL!  : T::adds() Compared values are not the same\n   Actual   (f()): 1\n   Expected (2)  : 2\n   Loc: [../tests/t.cpp(7)]\n", "T::adds() Compared values are not the same Actual (f()): 1 Expected (2) : 2"),
        ("../tests/t.cpp:7:test_adds:FAIL: Expected 2 Was 1\n", "Expected 2 Was 1"),
        ("thread 'adds' panicked at src/t.rs:7:5:\nassertion failed: no\nnote: run with\n", "assertion failed: no note: run with"),
        ("thread 'adds' panicked at 'no', src/t.rs:7:5\n", "no"),
        ("AssertionError: 1 == 2\n    at check (/usr/lib/a.js:2:3)\n    at /x/a.js:9:1\n", "AssertionError: 1 == 2"),
        ("At line 7 of file t.f90\nFortran runtime error: Index '4'\n", "Fortran runtime error: Index '4'"),
        ('Traceback (most recent call last):\n  File "/x/t.py", line 11, in <module>\n    import numpy as np\nModuleNotFoundError: No module named \'numpy\'\n', "ModuleNotFoundError: No module named 'numpy'"),
        ("", ""), ("oh no", ""),
    ],
)
def test_what_failed_is_said_in_a_line(output, said):
    assert what_failed(output) == said


def test_each_failure_of_a_program_with_many_tests(root):
    def failures(output, **known):
        return every_failure(TestResult("t", "FAIL", 0.1, output.replace("{root}", str(root)), **known), root / "build", root)

    two = "../tests/t.cpp:7: FAILED:\n  CHECK( a )\n\n/usr/x.h:1: FAILED:\n  no\n\n../tests/t.cpp:3: FAILED:\n  CHECK( b )\n\n../tests/t.cpp:3: FAILED:\n  CHECK( b )\n"
    assert failures(two) == [(("tests/t.cpp", 6), "CHECK( a )", []), (("tests/t.cpp", 2), "CHECK( b )", [])]
    assert failures("Error: no\n    at f ({root}/tests/t.cpp:7:14)\n    at {root}/tests/t.cpp:9:1\n") == [(("tests/t.cpp", 6), "Error: no", [])]
    assert failures("anything", failed_at=("tests/t.cpp", 1), message="left != right") == [(("tests/t.cpp", 1), "left != right", [])]
    assert failures("oh no") == []


GINKGO = """=== RUN   TestSuite
Running Suite: demo - {root}/tests
\x1b[38;5;9m[BeforeSuite] [FAILED] [7.482 seconds]\x1b[0m
{root}/tests/t.cpp:3

  \x1b[38;5;9m[FAILED] Expected success, but got an error:
      <*fs.PathError | 0x37>:
      fork/exec ../bin/gvproxy: no such file or directory\x1b[0m
  \x1b[38;5;9mIn \x1b[1m[BeforeSuite]\x1b[0m\x1b[38;5;9m at: \x1b[1m{root}/tests/t.cpp:7\x1b[0m \x1b[38;5;243m@ 12/28/26 08:34:22.8\x1b[0m
------------------------------
  [PANICKED] Test Panicked
  In [AfterSuite] at: /usr/lib/go/src/runtime/panic.go:336 @ 12/28/26 08:34:22.8
  [FAILED] Expected
      <int>: 1
  to equal
      <int>: 2
  In [It] at: {root}/tests/t.cpp:9 @ 12/28/26 08:34:23.8

Summarizing 2 Failures:
  [FAIL] [BeforeSuite]
  {root}/tests/t.cpp:7
--- FAIL: TestSuite (7.49s)
"""


def test_each_spec_of_ginkgo_that_failed_is_told_with_its_reason(root):
    output = GINKGO.replace("{root}", str(root))
    reason = "Expected success, but got an error: <*fs.PathError | 0x37>: fork/exec ../bin/gvproxy: no such file or directory"
    assert failing_place(output, root / "build", root) == ("tests/t.cpp", 6)
    assert what_failed(output) == reason
    found = every_failure(TestResult("TestSuite", "FAIL", 7.5, output), root / "build", root)
    assert found == [(("tests/t.cpp", 6), reason, []), (("tests/t.cpp", 8), "Expected <int>: 1 to equal <int>: 2", [])]


_OF_A_MAC = """==71==ERROR: AddressSanitizer: heap-use-after-free on address 0x6020 at pc 0x1 bp 0x2 sp 0x3
READ of size 4 at 0x6020 thread T0
    #0 0x1003 in first(int const*) t.cpp:7
    #1 0x1004 in main main.cpp:3
"""


def test_a_file_named_without_its_folder_is_the_only_one_of_that_name(root):
    """As a Mac's sanitizers name it."""
    [(place, said, _notes)] = every_failure(TestResult("t", "FAIL", 0.1, _OF_A_MAC), root / "build", root)
    assert place == ("tests/t.cpp", 6) and "used after it was freed" in said
    (root / "node_modules/a").mkdir(parents=True)
    (root / "node_modules/a/t.cpp").write_text("")
    assert failing_place(_OF_A_MAC, root / "build", root) == ("tests/t.cpp", 6)
    (root / "other").mkdir()
    (root / "other/t.cpp").write_text("")
    assert failing_place(_OF_A_MAC, root / "build", root) is None  # which of the two is not known
