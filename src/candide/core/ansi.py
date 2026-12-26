"""Terminal escapes: what tools are asked to print, and how to take it out again."""

import re
from collections.abc import Iterator, Mapping

COLOUR_ENV = {"CLICOLOR_FORCE": "1", "FORCE_COLOR": "1", "PY_COLORS": "1", "PYTHON_COLORS": "1"}
# For tests: a program that colours what it prints fails those that read it, and passes them everywhere else.
OWN_COLOURS: dict[str, str | None] = dict.fromkeys(COLOUR_ENV)

_FINAL = range(0x40, 0x7F)
_PLAIN = re.compile(r"[^\x1b\r]+")
_LOOK = re.compile(r"\x1b\[([\d;:]*)m")
_EXTENDED = {"5": 3, "2": 5}  # how many numbers 38 or 48 is with those after it
_ENDS = {22: ("bold", "dim"), 23: ("italic",), 24: ("underline",), 27: ("inverse",), 39: ("colour",), 49: ("background",)}
_SETS = {1: "bold", 2: "dim", 3: "italic", 4: "underline", 7: "inverse"} | {
    code: slot
    for slot, codes in {"colour": (*range(30, 39), *range(90, 98)), "background": (*range(40, 49), *range(100, 108))}.items()
    for code in codes
}


def with_colours(env: Mapping[str, str | None]) -> dict[str, str]:
    """What a program gets beside the user's own environment: colours are asked for, unless `env` says None of them."""
    return {name: value for name, value in {**COLOUR_ENV, **env}.items() if value is not None}


def strip_ansi(line: str) -> str:
    """The visible text of `line`, as PRISM's AnsiDecoder (src/text/ansi.cpp) sees it: escapes
    dropped, also when cut short, and a carriage return restarts the line at the next visible
    character (a progress bar redraws itself that way)."""
    text: list[str] = []
    mode = "text"
    restart = False
    at = 0
    while at < len(line):
        if mode == "text" and (plain := _PLAIN.match(line, at)):  # nearly all there is
            if restart:
                text.clear()
                restart = False
            text.append(plain[0])
            at = plain.end()
            continue
        char = line[at]
        at += 1
        if mode == "text":
            if char == "\x1b":
                mode = "esc"
            else:
                restart = True
        elif mode == "esc":
            mode = _after_esc(char)
        elif mode == "skip_one":
            mode = "text"
        elif mode == "csi":
            if char == "\x1b":
                mode = "esc"
            elif ord(char) in _FINAL:
                mode = "text"
        elif mode == "osc":
            if char == "\x07":
                mode = "text"
            elif char == "\x1b":
                mode = "osc_esc"
        elif mode == "osc_esc":
            mode = "text" if char == "\\" else _after_esc(char)
    return "".join(text)


def look_left_open(text: str) -> str:
    """The one escape that gives the colours and the look `text` ends with; "" when it closed them all."""
    look: dict[str, str] = {}
    for code in (code for found in _LOOK.finditer(text) for code in _codes(found[1])):
        number = int(re.match(r"\d*", code)[0] or 0)
        if number == 0:
            look.clear()
        for slot in _ENDS.get(number, ()):
            look.pop(slot, None)
        if number in _SETS:
            look[_SETS[number]] = code
    return f"\x1b[{';'.join(look.values())}m" if look else ""


def _codes(parameters: str) -> Iterator[str]:
    """Each code of one escape: `1;38;5;208` holds 1 and 38;5;208."""
    numbers = parameters.split(";")
    while numbers:
        extended = numbers[0] in ("38", "48") and len(numbers) > 1
        size = _EXTENDED.get(numbers[1], 1) if extended else 1
        yield ";".join(numbers[:size])
        numbers = numbers[size:]


def _after_esc(char: str) -> str:
    if char == "\x1b":
        return "esc"
    if char == "[":
        return "csi"
    if char == "]":
        return "osc"
    return "skip_one" if 0x20 <= ord(char) <= 0x2F else "text"
