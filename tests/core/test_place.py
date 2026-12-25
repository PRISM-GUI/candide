import pathlib

import pytest

from candide.core.place import Place, files_ending, in_project, place_of


@pytest.mark.parametrize(
    ("text", "place"),
    [
        (":42", Place("", 41, 0)),
        (":42:7", Place("", 41, 6)),
        (":", Place("", None, 0)),
        ("app.py:42", Place("app.py", 41, 0)),
        ("app.py:", Place("app.py", None, 0)),
        ("app.py:42:", Place("app.py", 41, 0)),
        ("app.py:0", Place("app.py", 0, 0)),
        ("../src/a.cpp:42:7: error: no member named 'x' in 'y'", Place("../src/a.cpp", 41, 6)),
        ("C:\\p\\a.cpp:42:7: error: x", Place("C:/p/a.cpp", 41, 6)),
        ("C:\\p\\a.cpp(42,7): error C2065: 'x'", Place("C:/p/a.cpp", 41, 6)),
        ("a.cpp(42)", Place("a.cpp", 41, 0)),
        ('  File "/home/me/my project/a.py", line 42, in f', Place("/home/me/my project/a.py", 41, 0)),
        ('Traceback (most recent call last):\n  File "a.py", line 3, in <module>\n', Place("a.py", 2, 0)),
        ("tests/test_a.py:12: AssertionError", Place("tests/test_a.py", 11, 0)),
        ("   --> src/main.rs:3:5", Place("src/main.rs", 2, 4)),
    ],
)
def test_a_place_is_read_as_programs_write_it(text, place):
    assert place_of(text) == place


@pytest.mark.parametrize("text", ["", "app", "src/app.py", "notes (1)", "notes (1).txt"])
def test_a_name_alone_is_no_place(text):
    assert place_of(text) is None


def test_the_path_is_the_projects():
    root = pathlib.Path("/home/me/p").absolute()
    assert in_project(root, str(root / "src/a.py").replace("\\", "/")) == "src/a.py"
    assert in_project(root, "../../src/a.cpp") == "src/a.cpp"
    assert in_project(root, "./a.py") == "a.py"


def test_a_path_of_another_machine_finds_the_file_that_shares_most_of_it():
    files = ["a.cpp", "lib/a.cpp", "src/core/a.cpp", "src/core/ba.cpp"]
    assert files_ending(files, "/ci/build/src/core/a.cpp") == ["src/core/a.cpp", "a.cpp", "lib/a.cpp"]
    assert files_ending(files, "none.cpp") == []
