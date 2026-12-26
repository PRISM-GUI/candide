import pathlib
from dataclasses import replace

import pytest

from candide.core import profiles
from candide.core.profiles import Function, elsewhere, read, short_cpp, symbol_name

OURS = """\
MainThread;<module> (/p/a.py:1);load (/p/a.py:3);read (/p/a.py:9) 400000
MainThread;<module> (/p/a.py:1);load (/p/a.py:3) 100000
MainThread;<module> (/p/a.py:1);solve (/p/a.py:12);solve (/p/a.py:12) 500000
"""


def _rows(profile):
    return {row.label: (round(row.own, 3), round(row.total, 3), round(row.share, 3)) for row in profile.rows}


def test_each_function_has_its_own_time_and_the_whole_one_and_recursion_counts_once():
    profile = read(OURS, "a.py", unit="s", per_unit=1e6, threads=True)
    assert _rows(profile) == {
        "solve": (0.5, 0.5, 0.5), "read": (0.4, 0.4, 0.4), "load": (0.1, 0.5, 0.5), "a.py": (0, 1, 1),
    }
    assert [row.label for row in profile.rows] == ["solve", "read", "load", "a.py"]
    assert profile.functions["read"] == Function("read", "/p/a.py", 9)
    assert (("MainThread", "a.py", "load"), 0.1) in profile.stacks
    assert profile.functions["MainThread"].is_thread


def test_lines_that_say_nothing_are_passed_over():
    text = "\n\nhello\n;;; 3\na;b nan\na;b -1\na;b inf\na 1e999\n 5\na;b 2\r\na;b 1.5\n" + "x" * 5000 + "\n"
    assert read(text, "x").stacks == ((("a", "b"), 3.5),)
    empty = read("", "x")
    assert (empty.stacks, empty.rows, empty.total) == ((), (), 0)
    assert "0 samples" in profiles.hottest(empty, pathlib.Path("/p"), 5)


def test_what_py_spy_writes_has_the_line_that_ran():
    text = "main (a.py:9);work (a.py:3) 5\nmain (a.py:8);work (a.py:4) 2\nmain (a.py:9);f.<lambda> (a.py:5) 1\nmain (a.py:9);f.<lambda> (a.py:6) 1\n"
    profile = read(text, "x")
    assert _rows(profile)["work"] == (7, 7, 0.778) and profile.functions["main"].line == 8
    assert {"f.<lambda> (a.py:5)", "f.<lambda> (a.py:6)"} <= profile.functions.keys()


def test_a_place_on_windows_and_names_that_only_look_like_one():
    profile = read(r"f (C:\Program Files (x86)\a.py:3);g (int);h (x:y);k (:3) 1", "x")
    assert profile.functions["f"] == Function("f", r"C:\Program Files (x86)\a.py", 3)
    assert [each.path for each in profile.functions.values()][1:] == ["", "", ""]


def test_two_functions_of_one_name_are_told_apart():
    text = "run (/p/a.py:1) 1\nrun (/p/b.py:1) 1\nrun (/q/b.py:1) 1\nrun (/q/c.py:4) 1\nrun 1\n"
    names = set(read(text, "x").functions)
    assert names == {"run (a.py)", "run (/p/b.py:1)", "run (/q/b.py:1)", "run (c.py)", "run"}


def test_a_large_profile_is_cut(monkeypatch):
    monkeypatch.setattr(profiles, "MOST_STACKS", 2)
    profile = read("a 1\nb 1\nc 1\na 1\n", "x", note="so")
    assert _rows(profile) == {"a": (2, 2, 0.667), "b": (1, 1, 0.333)}
    assert profile.note == "so; 1 stacks more are not counted"
    assert len(read(";".join(["a", "b"] * 5000) + " 1", "x").stacks[0][0]) == 1000


@pytest.mark.parametrize(
    "name, short, parts",
    [
        ("std::vector<int, std::allocator<int> >::push_back(int const&)", "std::vector<\u2026>::push_back", ["std", "vector", "push_back"]),
        ("void app::draw<(app::Kind)1>(int) const", "void app::draw<\u2026>", ["app", "draw"]),
        ("(anonymous namespace)::step(float)", "{anonymous}::step", ["step"]),
        ("solve.isra.0", "solve", ["solve"]),
        ("solve(int) [clone .cold]", "solve", ["solve"]),
        ("A::operator()(int) const", "A::operator()(int) const", []),
        ("A::operator<(A const&)", "A::operator<(A const&)", []),
        ("[libc.so.6]", "[libc.so.6]", ["[libc.so.6]"]),
        ("main", "main", ["main"]),
    ],
)
def test_short_names_of_cpp(name, short, parts):
    assert short_cpp(name) == short
    assert symbol_name(Function(name)) == parts


def test_the_hottest_as_text():
    profile = read(OURS, "a.py", unit="s", per_unit=1e6, threads=True, note="waiting counts")
    assert profiles.hottest(profile, pathlib.Path("/p"), 2).splitlines() == [
        "a.py: 1.00 s in all (waiting counts)",
        "500.0 ms own (50%), 500.0 ms with what it calls (50%): solve, a.py:12",
        "400.0 ms own (40%), 400.0 ms with what it calls (40%): read, a.py:9",
    ]
    assert len(profiles.hottest(profile, pathlib.Path("/p"), -3).splitlines()) == 2


def test_a_file_on_another_computer_is_known_by_its_name():
    root = pathlib.PureWindowsPath(r"C:\work")
    for path in (r"\\server\share\a.py", "//server/share/a.py", r"\\?\UNC\server\share\a.py", r"\\.\pipe\x"):
        assert elsewhere(Function("f", path, 1), root)
        assert not elsewhere(Function("f", path, 1), pathlib.PureWindowsPath(path).parent)  # a project that is there
    for path in ("a.py", "/usr/lib/a.py", r"C:\python\a.py", "../a.py"):
        assert not elsewhere(Function("f", path, 1), root)


def test_a_second_profile_says_what_changed():
    def said(unit, total, before):
        return profiles.change(replace(profiles.read(f"f {total}", "x", unit=unit), before=before))

    assert said("s", 3, 4.0) == "25% less than before (4.00 s)" and said("s", 5, 4.0) == "25% more than before (4.00 s)"
    assert said("s", 400, 401.0) == "as before" and said("s", 4, 0.0) == ""
    assert said("bytes", 5000, 5100.0) == "100 bytes less than before" and said("bytes", 5000, 5000.0) == "as before"
