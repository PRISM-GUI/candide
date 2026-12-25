"""LaTeX formulas as pictures, drawn by ziamath from its own font. A page names one by an address that holds the formula, so
that whoever loads the page's pictures needs nothing else."""

from __future__ import annotations

import base64
import binascii
import functools
import re
import threading

FORMULA = "candide-formula:"  # begins the address of one
LONGEST = 3000  # letters
_SIZE = 19  # of its letters, more than those of the text around: indices stay readable
_SCALE = 2  # pixels per unit: sharp on a dense screen
_WIDEST, _HIGHEST = 2000, 1500
_LIGHT_INK, _DARK_INK = "#24292f", "#d6daea"
_NO_NUMBER = re.compile(r"\\begin\{(align|gather)\}|\\end\{(align|gather)\}")
_LEFT_OUT = re.compile(r"\\(?:label|tag\*?)\s*\{[^{}]*\}|\\(?:nonumber|notag)\b")
_ARRAY = re.compile(r"\\(begin|end)\{eqnarray\*?\}")
_drawing = threading.Lock()  # ziamath keeps its fonts and settings in one place


def address_of(latex: str) -> str:
    return FORMULA + base64.urlsafe_b64encode(latex.encode("utf-8", "replace")).decode()


@functools.lru_cache(maxsize=500)
def draw_formula(address: str, light: bool) -> tuple[bytes, float]:
    """The PNG, and its pixels per unit; ValueError for a formula that cannot be drawn."""
    try:
        latex = base64.urlsafe_b64decode(address.removeprefix(FORMULA)).decode()
    except (binascii.Error, UnicodeDecodeError) as error:
        raise ValueError("it holds no formula") from error
    if len(latex) > LONGEST:
        raise ValueError("it is too long")
    import resvg_py  # both only now: most windows show no formula
    import ziamath

    ink = _LIGHT_INK if light else _DARK_INK
    try:
        with _drawing:
            drawn = ziamath.Latex(_as_known(latex), size=_SIZE, color=ink)
            width, height = drawn.getsize()
            svg = drawn.svg() if width <= _WIDEST and height <= _HIGHEST else ""
    except Exception as error:  # its reader raises whatever comes: ParseError, KeyError, AssertionError...
        raise ValueError(f"it cannot be read: {error or type(error).__name__}") from error
    if not svg:
        raise ValueError("it is too large")
    # the line over or under letters keeps its own colour
    return bytes(resvg_py.svg_to_bytes(svg_string=svg.replace('"black"', f'"{ink}"'), zoom=_SCALE)), _SCALE


def _as_known(latex: str) -> str:
    """In the words ziamath has: no number beside an equation, since those of a page are not counted."""
    if _ARRAY.search(latex):
        latex = _ARRAY.sub(r"\\\1{align*}", re.sub(r"&([^&\\]*)&", r"&\1", latex))
    return _NO_NUMBER.sub(lambda found: found[0].replace("}", "*}"), _LEFT_OUT.sub("", latex)).strip()
