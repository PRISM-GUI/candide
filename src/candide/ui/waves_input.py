"""What a terminal's keys and mouse say, as the Waves tab hears it (xterm's codes, with SGR mouse reports). Pure."""

from __future__ import annotations

import re
from typing import NamedTuple

ASK_MOUSE = b"\x1b[?1000h\x1b[?1002h\x1b[?1006h"  # presses, moves while pressed, any column
_SAID = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])|\x1b(?:\[|O)([A-H])|\x1b\[([1-8])~|([ -~])")
_KEYS = {b"A": "up", b"B": "down", b"C": "right", b"D": "left", b"H": "home", b"F": "end"}
_NUMBERED = {b"1": "home", b"4": "end", b"5": "page_up", b"6": "page_down", b"3": "delete", b"7": "home", b"8": "end"}
_CTRL, _MOVED, _WHEEL = 16, 32, 64
_RIGHT = 2


class Heard(NamedTuple):
    what: str  # "press", "drag", "release", "menu" (the right button), "wheel_up", "wheel_down", "key"
    key: str = ""
    column: int = 0  # from 0
    line: int = 0
    ctrl: bool = False


def heard(data: bytes) -> list[Heard]:
    return [each for match in _SAID.finditer(data) if (each := _one(match)) is not None]


def _one(match: re.Match) -> Heard | None:
    code, column, line, end, arrow, number, letter = match.groups()
    if code is not None:
        return _mouse(int(code), int(column) - 1, int(line) - 1, end == b"M")
    key = _KEYS.get(arrow) or _NUMBERED.get(number) or (letter or b"").decode()
    return Heard("key", key) if key else None


def _mouse(code: int, column: int, line: int, pressed: bool) -> Heard | None:
    ctrl, button = bool(code & _CTRL), code & 3
    if code & _WHEEL:
        return Heard("wheel_down" if button else "wheel_up", "", column, line, ctrl) if button < 2 else None
    if button == _RIGHT and pressed and not code & _MOVED:
        return Heard("menu", "", column, line, ctrl)
    if button != 0:
        return None
    what = "drag" if code & _MOVED else "press" if pressed else "release"
    return Heard(what, "", column, line, ctrl)
