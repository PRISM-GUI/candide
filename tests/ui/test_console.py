from candide.kernel import CellResult
from candide.ui.console import History, code_lines, output_lines


def test_code_shows_with_prompts():
    assert code_lines("x = 1") == [(">>> x = 1", "muted")]
    assert code_lines("for i in x:\n    print(i)") == [
        (">>> for i in x:", "muted"),
        ("...     print(i)", "muted"),
    ]


def test_output_shows_printed_text_then_the_value():
    result = CellResult(stdout="hello\nworld\n", stderr="", result="2", error=None)
    assert output_lines(result) == [("hello", "normal"), ("world", "normal"), ("2", "normal")]


def test_an_error_shows_its_traceback_and_nothing_printed_is_lost():
    result = CellResult(
        stdout="before\n",
        stderr="warn\n",
        result=None,
        error="Traceback (most recent call last):\nZeroDivisionError: division by zero\n",
    )
    assert output_lines(result) == [
        ("before", "normal"),
        ("warn", "normal"),
        ("Traceback (most recent call last):", "error"),
        ("ZeroDivisionError: division by zero", "error"),
    ]


def test_nothing_to_show_gives_no_line():
    assert output_lines(CellResult(stdout="", stderr="", result=None, error=None)) == []


def test_history_walks_back_and_forth_and_ends_on_the_draft():
    history = History()
    history.add("a = 1")
    history.add("b = 2")
    assert history.older("draft") == "b = 2"
    assert history.older("b = 2") == "a = 1"
    assert history.older("a = 1") == "a = 1"
    assert history.newer("a = 1") == "b = 2"
    assert history.newer("b = 2") == "draft"
    assert history.newer("draft") == "draft"


def test_down_before_any_up_keeps_what_is_being_typed():
    history = History()
    history.add("a = 1")
    assert history.newer("typed") == "typed"


def test_history_skips_a_repeat_and_restarts_after_an_entry():
    history = History()
    history.add("x")
    history.add("x")
    history.add("y")
    assert history.older("") == "y"
    history.add("z")
    assert history.older("") == "z"
    assert history.older("z") == "y"
    assert history.older("y") == "x"

