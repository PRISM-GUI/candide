"""LaTeX formulas as pictures, drawn by ziamath from its own font. A page names one by an address that holds the formula, so
that whoever loads the page's pictures needs nothing else."""

from __future__ import annotations

import base64
import binascii
import functools
import re
import secrets
import threading
from xml.etree import ElementTree

# Begins the address of one. New each time Candide starts: a page others wrote cannot hold one, only what drew it here made it.
FORMULA = f"candide-formula:{secrets.token_hex(8)}-"
_IN_LINE = "."  # after it, for one among words
_LONGEST = 10_000  # letters
_MOST_WORK = 4000  # about a millisecond each
_NO_LEVEL = {"math", "mrow", "mstyle", "mtr", "mtd"}  # they cost no more than what they hold
# Those that define commands, whatever comes after: one made of others, made of others, never ends.
_DEFINES = re.compile(r"\\(?:(?:re)?new(?!line|page)|provide|def|gdef|edef|xdef|let|Declare)")
_SIZE = 19  # of its letters, more than those of the text around: indices stay readable
_IN_LINE_SIZE = 17  # of one among words
_SCALE = 2  # pixels per unit: sharp on a dense screen
_WIDEST, _HIGHEST = 3000, 1500
_LIGHT_INK, _DARK_INK = "#24292f", "#d6daea"
_NO_NUMBER = re.compile(r"\\begin\{(align|gather)\}|\\end\{(align|gather)\}")
_LEFT_OUT = re.compile(r"\\(?:label|tag\*?)\s*\{[^{}]*\}|\\(?:nonumber|notag)\b")
_ROOM_AFTER_LINE = re.compile(r"(?<!\\)((?:\\\\)+)\s*\[\s*-?[\d.]+\s*(?:pt|px|ex|em|mm|cm|in|mu)\s*\]")  # `\\[4pt]`: ziamath writes it out
_ARRAY = re.compile(r"\\(begin|end)\{eqnarray\*?\}")
_drawing = threading.Lock()  # ziamath keeps its fonts and settings in one place


_VIEW = re.compile(r'viewBox="\S+ (\S+) \S+ (\S+)"')


def address_of(latex: str, in_line: bool = False) -> str:
    return FORMULA + (_IN_LINE if in_line else "") + base64.urlsafe_b64encode(latex.encode("utf-8", "replace")).decode()


@functools.lru_cache(maxsize=500)
def draw_formula(address: str, light: bool) -> tuple[bytes, float, float | None]:
    """The PNG, its pixels per unit and, for one among words, how far it goes below the line they stand on; ValueError for
    a formula that cannot be drawn."""
    written = address.removeprefix(FORMULA)
    in_line = written.startswith(_IN_LINE)
    try:
        latex = base64.urlsafe_b64decode(written.removeprefix(_IN_LINE)).decode()
    except (binascii.Error, UnicodeDecodeError) as error:
        raise ValueError("it holds no formula") from error
    if len(latex) > _LONGEST:
        raise ValueError("it is too long")
    latex = _as_known(latex)
    if _DEFINES.search(latex):
        raise ValueError("it defines commands")
    import resvg_py  # these only now: most windows show no formula
    import ziamath
    from ziamath.tex import tex2mml

    ink = _LIGHT_INK if light else _DARK_INK
    try:
        with _drawing:
            formula = _with_both_bounds(ElementTree.fromstring(tex2mml(latex, inline=in_line)))
            if _work(formula) > _MOST_WORK:
                raise ValueError("it takes too long")
            formula.set("mathcolor", ink)
            drawn = ziamath.Math(formula, size=_IN_LINE_SIZE if in_line else _SIZE)
            width, height = drawn.getsize()
            svg = drawn.svg() if 0 < width <= _WIDEST and 0 < height <= _HIGHEST else ""
    except Exception as error:  # its reader raises whatever comes: ParseError, KeyError, AssertionError...
        raise ValueError(f"it cannot be read: {str(error) or type(error).__name__}") from error
    if not svg:
        raise ValueError("it is empty or too large")
    # the line over or under letters keeps its own colour
    picture = bytes(resvg_py.svg_to_bytes(svg_string=svg.replace('"black"', f'"{ink}"'), zoom=_SCALE))
    return picture, _SCALE, _depth(svg) if in_line else None


def _with_both_bounds(formula: ElementTree.Element) -> ElementTree.Element:
    """A sum with one bound gets an empty second one: ziamath 0.13
    makes the brackets around it, `\\left(\\sum_k q\\right)`, 2000 units tall."""
    for element in formula.iter():
        space, _end, name = element.tag.rpartition("}")
        if name in ("msub", "msup") and len(element) == 2 and element[0].tag.endswith("}mo"):
            element.tag = f"{space}}}msubsup"
            element.insert(2 if name == "msub" else 1, ElementTree.Element(f"{space}}}mrow"))
    return formula


def _depth(svg: str) -> float | None:
    """Its letters stand on the line at 0."""
    top, height = map(float, view.groups()) if (view := _VIEW.search(svg)) else (0.0, 0.0)
    return top + height if height else None


def _work(formula: ElementTree.Element) -> int:
    """That of drawing it: ziamath draws what an element holds twice, to know its size first."""
    work, left = 0, [(formula, 0)]
    while left and work <= _MOST_WORK:
        element, depth = left.pop()
        work += 1 << depth
        fenced = any(child.get("fence") or child.get("stretchy") == "true" for child in element)
        deeper = depth + (len(element) > 0 and (fenced or element.tag.rpartition("}")[2] not in _NO_LEVEL))
        left += [(child, deeper) for child in element]
    return work


def _as_known(latex: str) -> str:
    """In the words ziamath has: no number beside an equation, since those of a page are not counted."""
    if _ARRAY.search(latex):
        latex = _ARRAY.sub(r"\\\1{align*}", re.sub(r"&([^&\\]*)&", r"&\1", latex))
    return _NO_NUMBER.sub(lambda found: found[0].replace("}", "*}"), _LEFT_OUT.sub(" ", _ROOM_AFTER_LINE.sub(r"\1", latex))).strip()
