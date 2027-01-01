"""How a command that waits for the user's approval reads: a line, and the whole of what a line has no room for. Pure."""

from __future__ import annotations

import re
import textwrap
import unicodedata
from collections.abc import Mapping

_SEEN = "LMNPS"  # letters, marks, numbers, punctuation and symbols, by the first letter of their category
_BLANK = (  # but those of them that draw nothing
    (0x034F, 0x034F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x2800, 0x2800), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFFA0, 0xFFA0),
    (0xE0000, 0xE0FFF),
)
_EMOJI_MARK = "\ufe0f"
_GAP = re.compile(r"\n *\n *\n *\n| {60}")  # what follows could stay out of sight


def approval_line(command: str, arguments: Mapping[str, object]) -> str:
    """The short arguments first: a long one never hides where a command goes. Of a text of several lines, the first one:
    `approval_whole` has it all."""
    told = {name: _first_line(value) for name, value in arguments.items()}
    ordered = dict(sorted(told.items(), key=lambda item: len(str(item[1]))))
    return f"{command} {ordered}" if ordered else command


def approval_whole(arguments: Mapping[str, object]) -> str:
    """The texts of several lines, each under its name and set in from it, so that none can pass for the next one; "" when
    the line says it all."""
    return "\n\n".join(f"{name}:\n{textwrap.indent(value, '  ', lambda _line: True)}" for name, value in arguments.items() if _is_long(value))


def hidden_in(text: str) -> str:
    """What could keep the user from seeing all that they approve, in words; "" when they see it as it is."""
    for before, each in zip(f" {text}", text):
        if not (each in " \n\t" or _draws(each) or each == _EMOJI_MARK and unicodedata.category(before) == "So" and _draws(before)):
            return f"a character that does not show (U+{ord(each):04X})"
    return "a large gap, after which words could be missed" if _GAP.search(text.expandtabs()) else ""


def shown_name(name: str) -> str:
    """A file's name on a line of its own. With something in it that does not show, all is written out, its spaces too; so is a
    backslash, or a name that holds one could read as another's."""
    plain = not hidden_in(name) and not any(each in name for each in "\n\t\\") and name == name.strip()
    return name if plain else name.encode("unicode_escape").decode().replace(" ", "\\x20")


def _draws(each: str) -> bool:
    return unicodedata.category(each)[0] in _SEEN and not any(first <= ord(each) <= last for first, last in _BLANK)


def _is_long(value: object) -> bool:
    return isinstance(value, str) and "\n" in value.strip("\n")


def _first_line(value: object) -> object:
    return f"{value.strip(chr(10)).partition(chr(10))[0]} \u2026" if _is_long(value) else value
