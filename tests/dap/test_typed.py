from concurrent.futures import Future

import pytest

from candide.core.debugger import EvalResult
from candide.dap.connection import AdapterEnded, DapError
from candide.dap.typed import value_of, value_or_command


class Gdb:
    """Answers as gdb's console: a text, or the error it gives."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def evaluate(self, command, frame_id, context):
        command = f"print -- {command}" if context == "print" else command
        self.asked.append(command)
        answer, future = self.answers[command], Future()
        future.set_exception(answer) if isinstance(answer, Exception) else future.set_result(EvalResult(answer, "", 0))
        return future


def _typed(text, **answers):
    gdb = Gdb({"print -- " + text: answers["value"], text: answers.get("command", AssertionError("asked")), text[1:]: answers.get("rest", "")})
    return gdb, lambda: value_or_command(gdb, text, 7).value


def test_a_variable_named_as_a_command_shows_its_value_and_the_program_stays():
    gdb, answer = _typed("s", value="6.5")
    assert answer() == "6.5" and gdb.asked == ["print -- s"]


def test_a_command_runs_when_the_text_is_no_expression():
    _gdb, answer = _typed("info locals", value=DapError('No symbol "info" in current context.'), command="total = 6.5")
    assert answer() == "total = 6.5"


def test_a_name_that_is_neither_says_so_as_a_value():
    _gdb, answer = _typed("totl", value=DapError('No symbol "totl" in current context.'), command=DapError('Undefined command: "totl".  Try "help".'))
    with pytest.raises(DapError, match="No symbol"):
        answer()


def test_a_command_that_fails_says_why():
    _gdb, answer = _typed("delete 9", value=DapError("A syntax error in expression"), command=DapError("No breakpoint number 9."))
    with pytest.raises(DapError, match="No breakpoint"):
        answer()


def test_after_a_backquote_it_is_a_command_whatever_the_variables():
    gdb, answer = _typed("`s", value="3", rest="stepped")
    assert answer() == "stepped" and gdb.asked == ["s"]


def test_nothing_more_is_asked_once_the_debugger_ended():
    gdb, answer = _typed("s", value=AdapterEnded("ended"))
    with pytest.raises(AdapterEnded):
        answer()
    assert gdb.asked == ["print -- s"]


def test_the_number_gdb_gives_a_value_is_left_out():
    assert value_of("$12 = 6.5\n") == "6.5\n" and value_of("price = $1 = 2") == "price = $1 = 2"
