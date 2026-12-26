"""What a Python kernel has in memory: the expressions that ask it (`Session.ask`), and its answers read. The answers are untrusted."""

from __future__ import annotations

import json
import pathlib
from typing import NamedTuple

from candide import debug_helper
from candide.core.notebook_kernel import HELPER

_LISTS = HELPER.with_name("kernel_variables.py")
_WRITES = pathlib.Path(debug_helper.__file__).with_name("python_value.py")
_LONGEST = 200

ALL = f"__import__('runpy').run_path({str(_LISTS)!r})['variables'](get_ipython())"


class Variable(NamedTuple):
    name: str
    type: str
    size: str  # how many it has: "12", "1000 × 3"
    value: str  # shortened
    opens: bool  # it can be read as a table


def read(text: str) -> list[Variable]:
    try:
        said = json.loads(text)
        return [Variable(*(str(each[key])[:_LONGEST] for key in Variable._fields[:-1]), each["opens"] is True) for each in said]
    except (ValueError, TypeError, KeyError, RecursionError):
        return []


def written(name: str, path: pathlib.Path) -> str:
    """Asks for the variable as a table, in the file `path`: `written_said` reads what it says."""
    if not name.isidentifier():
        raise ValueError(f"{name} is not a variable")
    return f"__import__('runpy').run_path({str(_WRITES)!r})['write'](get_ipython().user_ns[{name!r}], {str(path)!r})"


def written_said(answer: str) -> str:
    """What to say of the table; ValueError with why there is none."""
    word, _, rest = answer.partition(" ")
    if word != "done":
        raise ValueError(rest or answer)
    return rest
