"""A session on a board, whose rows of the program are changed and whose own are not."""

from concurrent.futures import Future

import pytest

from candide.dap.registers import WithBoard

_TASKS = 2**39  # where the rows this side makes up begin: over any number an adapter gives


class Session:
    def __init__(self):
        self.asked = []

    def set_value(self, expression, value, frame_id, holder=0, name=""):
        self.asked.append((expression, value, frame_id, holder, name))
        done: Future = Future()
        done.set_result(value)
        return done


def test_a_value_of_the_program_is_changed_by_the_session():
    session = Session()
    board = WithBoard(session, None)

    assert board.set_value("x", "5", 1000, 10, "x").result(10) == "5"
    assert session.asked == [("x", "5", 1000, 10, "x")]


@pytest.mark.parametrize("holder", [_TASKS, 2**40])
def test_a_register_or_a_task_of_the_chip_is_no_value_to_change(holder):
    session = Session()
    board = WithBoard(session, None)

    with pytest.raises(ValueError, match="only the program's own variables can be changed"):
        board.set_value("ODR", "0", 1000, holder, "ODR").result(10)
    assert session.asked == []
