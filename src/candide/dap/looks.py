"""How gdb and lldb are asked to say the values of a program: with helpers of ours that they load, and the expressions they give for each value."""

from __future__ import annotations

import pathlib
import re

from candide import debug_helper

_FOLDER = pathlib.Path(debug_helper.__file__).parent
# lldb names a value by the members of the library it is in (`by_name._M_t._M_impl._M_header._M_left->[0]`), which is no expression, or by a cast.
_NO_PATH = re.compile(r"\A(?:\*?\(|\d)|[.>](?:\[|_M_|__)")
_CAST = re.compile(r"\(([\w:<>,\s*&]*\bconst\b[\w:<>,\s*&]*)\)")
_THROWN = {"gdb": "python candide_thrown()", "lldb": "`script lldb_look.candide_thrown()"}  # printed by our helpers
_THROWS = ("__cxa_throw", "__cxa_rethrow", "__cxa_begin_catch")
_TEXTS = re.compile(r"\bstd::basic_string(_view)?<char>")
_CONST = re.compile(r"\bconst\b\s*")


def command(argv: list[str], helper: str, reads_only: bool) -> list[str]:
    """What gdb is told as it starts. A call that crashes is taken back; on a board, no value is read before it is asked for: to read some changes them."""
    if helper != "gdb":
        return argv
    names = ["gdb_calls.py", "gdb_thrown.py", *([] if reads_only else ["gdb_look.py"])]
    told = ["set unwind-on-signal on", *(f"source {_FOLDER / name}" for name in names)]
    return [*argv, *(word for each in told for word in ("-iex", each))]


def arguments(given: dict, helper: str, reads_only: bool) -> dict:
    """What lldb's adapter is told with the program."""
    if helper != "lldb" or reads_only:
        return given
    load = f'command script import "{_FOLDER / "lldb_look.py"}"'
    return {"enableAutoVariableSummaries": True, **given, "initCommands": [*given.get("initCommands", []), load]}


def path(said: str, helper: str) -> str:
    """The expression that gives a value, as the debugger says it; "" when it is none: its name in what holds it then does."""
    return "" if helper == "lldb" and _NO_PATH.search(said) else said


def kind(said: str) -> str:
    return _TEXTS.sub(lambda found: f"std::string{found[1] or ''}", said)


def thrown(function: str, helper: str) -> str:
    """The command that says which C++ exception is thrown or caught, where the program stopped in `function` for one; "" elsewhere."""
    return _THROWN.get(helper, "") if function in _THROWS else ""


def asked(expression: str, helper: str) -> str:
    """lldb (seen in 22) looks for ever for the end of a cast to a const type, which gives the same value without it."""
    if helper != "lldb" or '"' in expression or "'" in expression:
        return expression
    return _CAST.sub(lambda found: f"({_CONST.sub('', found[1])})", expression)
