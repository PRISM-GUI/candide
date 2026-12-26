"""What a debugger's expression may be when the program is on a board: writing there can harm it, and gdb has functions of its own
that run commands on the computer. gdb's own guard ("hover") stops the writes, not `$_shell("...")`."""

import re
from itertools import pairwise

from candide.core.breakpoints import Breakpoint

WHY_NOT = "on a board, an expression only reads: names, numbers and operators, no call and no change; a hit count is a number"
_TOKEN = re.compile(r"\$?\w+|<<=|>>=|[-+*/%&|^=!<>]=|\+\+|--|->|::|&&|\|\||<<|>>|\S")  # the longest first, as gdb reads them
_WORD = re.compile(r"\$?\w+")
_READS = frozenset("== != <= >= -> :: && || << >> + - * / % & | ^ ~ ! < > . ? : , [ ] ( ) @".split())
_LOGGED = re.compile(r"{(.*?)}")  # as gdb takes them out of a log point's message


def only_reads(expression: str) -> bool:
    if not expression.replace("\t", " ").isprintable():
        return False  # what follows a line's end is another command
    tokens = _TOKEN.findall(expression)
    return all(token in _READS or _WORD.fullmatch(token) for token in tokens) and not any(
        after == "(" and (before in (")", "]") or _WORD.fullmatch(before)) for before, after in pairwise(tokens)
    )


def breakpoint_only_reads(each: Breakpoint) -> bool:
    count = each.hit_condition.strip()
    return (not count or re.fullmatch("[0-9]+", count) is not None) and all(map(only_reads, [each.condition, *_LOGGED.findall(each.log_message)]))
