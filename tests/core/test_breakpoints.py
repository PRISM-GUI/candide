import pytest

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


def test_editing_a_line_without_a_breakpoint_creates_one_with_the_condition():
    breakpoints = Breakpoints()

    breakpoints.edit("a.py", 3, condition="i == 3")

    assert breakpoints.lines("a.py") == [3]
    assert breakpoints.get("a.py", 3).condition == "i == 3"
    assert breakpoints.marks("a.py") == [(3, "breakpoint-conditional")]


def test_editing_an_empty_condition_clears_it_and_keeps_the_breakpoint():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 3, condition="i == 3")

    breakpoints.edit("a.py", 3, condition="")

    assert breakpoints.get("a.py", 3).condition == ""
    assert breakpoints.marks("a.py") == [(3, "breakpoint")]


def test_editing_one_field_leaves_the_others_alone():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 3, condition="i == 3")

    breakpoints.edit("a.py", 3, hit_condition=">= 2")

    assert breakpoints.get("a.py", 3).condition == "i == 3"
    assert breakpoints.get("a.py", 3).hit_condition == ">= 2"


@pytest.mark.parametrize(
    ("fields", "kind"),
    [
        ({}, "breakpoint"),
        ({"condition": "x"}, "breakpoint-conditional"),
        ({"hit_condition": "3"}, "breakpoint-conditional"),
        ({"log_message": "x={x}"}, "logpoint"),
        ({"log_message": "x={x}", "condition": "x"}, "logpoint"),
        ({"enabled": False}, "breakpoint-disabled"),
        ({"enabled": False, "log_message": "m"}, "breakpoint-disabled"),
    ],
)
def test_the_gutter_kind_follows_what_the_breakpoint_holds(fields, kind):
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, **fields)

    assert breakpoints.marks("a.py") == [(1, kind)]


def test_a_disabled_breakpoint_is_still_a_line_of_the_file():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, enabled=False)

    assert breakpoints.lines("a.py") == [1]
    assert breakpoints.paths() == ["a.py"]


def test_toggling_a_conditional_breakpoint_removes_it():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, condition="x")

    assert breakpoints.toggle("a.py", 1) is False
    assert breakpoints.lines("a.py") == []


def test_an_edit_of_a_field_is_heard_though_the_lines_are_the_same():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 1)
    seen = []
    breakpoints.observe(lambda path, lines: seen.append((path, lines)))

    breakpoints.edit("a.py", 1, condition="x")
    breakpoints.edit("a.py", 1, condition="x")

    assert seen == [("a.py", [1])]


def test_moving_the_lines_carries_each_breakpoints_fields_along():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, condition="a")
    breakpoints.edit("a.py", 5, log_message="b")

    breakpoints.set_lines("a.py", [2, 6])

    assert breakpoints.get("a.py", 2).condition == "a"
    assert breakpoints.get("a.py", 6).log_message == "b"
    assert breakpoints.get("a.py", 1) is None


def test_a_line_the_adapter_moved_moves_the_breakpoint_and_keeps_its_fields():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 3, condition="x")

    breakpoints.apply_results("a.py", [(3, True, 5, "")])

    assert breakpoints.lines("a.py") == [5]
    assert breakpoints.get("a.py", 5).condition == "x"


def test_an_unverified_breakpoint_shows_disabled_with_the_adapters_message():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 3)

    breakpoints.apply_results("a.py", [(3, False, None, "no code here")])

    assert breakpoints.marks("a.py") == [(3, "breakpoint-disabled")]
    assert "no code here" in breakpoints.get("a.py", 3).describe()


def test_a_later_verification_makes_it_a_plain_breakpoint_again():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 3)
    breakpoints.apply_results("a.py", [(3, False, None, "pending")])

    breakpoints.apply_results("a.py", [(3, True, None, "")])

    assert breakpoints.marks("a.py") == [(3, "breakpoint")]


def test_a_result_for_a_line_that_is_no_longer_a_breakpoint_is_ignored():
    breakpoints = Breakpoints()

    breakpoints.apply_results("a.py", [(3, True, 5, "")])

    assert breakpoints.lines("a.py") == []


def test_forgetting_the_verification_makes_every_breakpoint_plain_again():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 3)
    breakpoints.apply_results("a.py", [(3, False, None, "pending")])

    breakpoints.reset_verification()

    assert breakpoints.marks("a.py") == [(3, "breakpoint")]


def test_the_description_says_what_the_breakpoint_holds():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, condition="i == 3", hit_condition=">= 2")
    breakpoints.edit("a.py", 2, log_message="x is {x}")

    assert "i == 3" in breakpoints.get("a.py", 1).describe()
    assert ">= 2" in breakpoints.get("a.py", 1).describe()
    assert "x is {x}" in breakpoints.get("a.py", 2).describe()
    assert breakpoints.get("a.py", 1).describe() != ""


COND = "breakpoint-conditional"


def test_deleting_a_dotted_line_keeps_the_fields_of_the_dots_that_moved():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 5, condition="a")
    breakpoints.edit("a.py", 10, condition="b")
    breakpoints.edit("a.py", 20, log_message="c", enabled=False)

    breakpoints.set_marks("a.py", [(7, COND), (17, "breakpoint-disabled")])

    assert breakpoints.get("a.py", 7).condition == "b"
    assert breakpoints.get("a.py", 17).log_message == "c"
    assert breakpoints.get("a.py", 17).enabled is False


def test_deleting_the_last_dotted_line_keeps_the_ones_above():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 5, condition="a")
    breakpoints.edit("a.py", 10, condition="b")
    breakpoints.edit("a.py", 20, condition="c")

    breakpoints.set_marks("a.py", [(5, COND), (10, COND)])

    assert [breakpoints.get("a.py", line).condition for line in (5, 10)] == ["a", "b"]


def test_inserting_lines_above_while_deleting_a_dot_below_keeps_the_survivors_fields():
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 5, condition="a")
    breakpoints.edit("a.py", 10, condition="b")
    breakpoints.edit("a.py", 20, condition="c")

    breakpoints.set_marks("a.py", [(6, COND), (11, COND)])

    assert [breakpoints.get("a.py", line).condition for line in (6, 11)] == ["a", "b"]


def test_a_negative_saved_line_is_brought_to_the_first_line():
    breakpoints = Breakpoints()
    breakpoints.restore({"a.py": [{"line": -4}]})

    breakpoints.clamp("a.py", 10)

    assert breakpoints.lines("a.py") == [0]
