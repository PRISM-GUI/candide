"""What the user types while the program is paused, for gdb. Its own console takes any text for a command, so that `s`, `n` or `total` step the
program or are no command at all, whatever the variables are named. Here a value comes first, as with lldb."""

from __future__ import annotations

import re

from candide.core.debugger import EvalResult
from candide.dap.connection import AdapterEnded, DapError

_PATIENCE = 60.0
_COMMAND = "`"  # before it, a command and nothing else: as lldb-dap has it
_NUMBER = re.compile(r"\A\$\d+ = ")  # the name gdb gives the value
_NO_COMMAND = ("Undefined command", "Ambiguous command")


def value_or_command(session, text: str, frame_id: int) -> EvalResult:
    if text.startswith(_COMMAND):
        return _run(session, text[1:], frame_id)
    try:
        return session.evaluate(text, frame_id, "print").result(_PATIENCE)
    except AdapterEnded:
        raise
    except DapError as error:
        no_value = error
    try:
        return _run(session, text, frame_id)
    except DapError as error:
        if str(error).startswith(_NO_COMMAND):
            raise no_value from None
        raise


def value_of(printed: str) -> str:
    return _NUMBER.sub("", printed, count=1)


def _run(session, command: str, frame_id: int) -> EvalResult:
    return session.evaluate(command, frame_id, "repl").result(_PATIENCE)
