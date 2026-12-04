from candide.core.breakpoints import Breakpoints


def test_toggling_adds_a_breakpoint_then_removes_it():
    breakpoints = Breakpoints()

    assert breakpoints.toggle("a.py", 3) is True
    assert breakpoints.lines("a.py") == [3]
    assert breakpoints.toggle("a.py", 3) is False
    assert breakpoints.lines("a.py") == []


def test_breakpoints_are_kept_per_path_and_sorted():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 5)
    breakpoints.toggle("a.py", 1)
    breakpoints.toggle("b.py", 2)

    assert breakpoints.lines("a.py") == [1, 5]
    assert breakpoints.lines("b.py") == [2]
    assert breakpoints.lines("c.py") == []
    assert breakpoints.paths() == ["a.py", "b.py"]


def test_observers_hear_the_path_and_its_new_lines():
    breakpoints = Breakpoints()
    seen = []
    breakpoints.observe(lambda path, lines: seen.append((path, lines)))

    breakpoints.toggle("a.py", 4)
    breakpoints.toggle("a.py", 1)
    breakpoints.toggle("a.py", 4)

    assert seen == [("a.py", [4]), ("a.py", [1, 4]), ("a.py", [1])]


def test_set_lines_replaces_the_lines_and_says_nothing_when_they_are_the_same():
    breakpoints = Breakpoints()
    seen = []
    breakpoints.toggle("a.py", 1)
    breakpoints.observe(lambda path, lines: seen.append((path, lines)))

    breakpoints.set_lines("a.py", [1])
    breakpoints.set_lines("a.py", [3, 2])

    assert breakpoints.lines("a.py") == [2, 3]
    assert seen == [("a.py", [2, 3])]


def test_a_path_left_with_no_lines_is_no_longer_listed():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 1)
    breakpoints.toggle("a.py", 1)

    assert breakpoints.paths() == []
