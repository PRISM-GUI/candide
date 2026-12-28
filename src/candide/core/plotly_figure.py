"""What a notebook keeps of a Plotly figure (https://plotly.com/chart-studio-help/json-chart-schema/), read without Plotly: its columns,
its colours, its axes."""

from __future__ import annotations

import base64
import colorsys
import html
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from candide.core.axis_ticks import Ticks, date_ticks, linear_ticks, log_ticks

MIME = "application/vnd.plotly.v1+json"
# Plotly's own, for a figure without a template.
COLOURS = ("#636efa", "#EF553B", "#00cc96", "#ab63fa", "#FFA15A", "#19d3f3", "#FF6692", "#B6E880", "#FF97FF", "#FECB52")
_PLASMA = ((0.0, "#0d0887"), (0.25, "#7e03a8"), (0.5, "#cc4778"), (0.75, "#f89540"), (1.0, "#f0f921"))
_TYPES = {"f8": "d", "f4": "f", "i1": "b", "u1": "B", "u1c": "B", "i2": "h", "u2": "H", "i4": "i", "u4": "I"}
_DATE = re.compile(r"\d{4}-\d\d(?:-\d\d(?:[T ]\d\d:\d\d.*)?)?")
_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,24}|(?:rgb|hsl)a?\([\d.,% ]{5,60}\)")
_NAMED = {
    "black": (0, 0, 0), "silver": (192, 192, 192), "gray": (128, 128, 128), "grey": (128, 128, 128), "white": (255, 255, 255),
    "maroon": (128, 0, 0), "red": (255, 0, 0), "purple": (128, 0, 128), "fuchsia": (255, 0, 255), "magenta": (255, 0, 255),
    "green": (0, 128, 0), "lime": (0, 255, 0), "olive": (128, 128, 0), "yellow": (255, 255, 0), "navy": (0, 0, 128),
    "blue": (0, 0, 255), "teal": (0, 128, 128), "aqua": (0, 255, 255), "cyan": (0, 255, 255), "orange": (255, 165, 0),
}
_TAG = re.compile(r"<[^<>]{1,200}>")

_MOST_TICKS = 200
_LONGEST = 2000  # letters of a text

Numbers = list[float | None]


def values_of(column: object) -> list:
    """A column, or the rows of a table: as a list, or as the packed numbers Plotly 6 writes."""
    if isinstance(column, list):
        return column
    if not isinstance(column, dict):
        return []
    flat = memoryview(base64.b64decode(column["bdata"])).cast(_TYPES[column["dtype"]]).tolist()
    shape = [int(side) for side in str(column.get("shape", "")).split(",") if side.strip()]
    if len(shape) < 2:
        return flat
    if len(shape) > 2:
        raise ValueError("a table of more than two sides")
    return [flat[at : at + shape[1]] for at in range(0, len(flat), shape[1])]


def words_of(said: object) -> str:
    """A title or a name, without its marks (`<b>`, `<br>`) nor what cannot be printed."""
    said = said.get("text") if isinstance(said, dict) else said
    if said in (None, ""):
        return ""
    words = " ".join(html.unescape(_TAG.sub(" ", str(said)[:_LONGEST])).split())
    return "".join(letter for letter in words if letter.isprintable())


def part(owner: dict, *names: str) -> dict:
    """What is under these names, one inside another; empty when it is not there."""
    for name in names:
        owner = owner.get(name) if isinstance(owner, dict) else None
    return owner if isinstance(owner, dict) else {}


def colour_of(said: object, other: str) -> str:
    """Somebody else may have written the figure: nothing but a colour goes in the drawing."""
    return said if isinstance(said, str) and _COLOUR.fullmatch(said) else other


def scale_of(said: object) -> list[tuple[float, tuple[int, int, int]]]:
    """A colour scale: places from 0 to 1, each with its red, green and blue."""
    try:
        return [(float(at), _rgb(colour)) for at, colour in said] if said else [(at, _rgb(colour)) for at, colour in _PLASMA]
    except (TypeError, ValueError):
        return scale_of(None)


def _rgb(colour: str) -> tuple[int, int, int]:
    """Its red, green and blue: a name, hex of three to eight digits, or what `rgb()` and `hsl()` say."""
    if not isinstance(colour, str):
        raise TypeError(f"a colour that is no text: {colour!r}")
    if named := _NAMED.get(colour.lower()):
        return named
    if found := re.fullmatch(r"#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", colour):
        digits = "".join(digit * 2 for digit in found[1]) if len(found[1]) < 5 else found[1]
        return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)
    if not (found := re.fullmatch(r"(rgba?|hsla?)\(\s*([\d.]+%?)[, ]+([\d.]+%?)[, ]+([\d.]+%?)[^)]*\)", colour)):
        raise ValueError(f"a colour that is not read: {colour}")
    if found[1].startswith("rgb"):
        return _whole(*(255 * _share(each, 255) for each in found.groups()[2:]))
    hue, share, light = (float(each.removesuffix("%")) for each in found.groups()[2:])
    return _whole(*(255 * each for each in colorsys.hls_to_rgb(hue / 360, light / 100, share / 100)))


def _share(value: str, most: float) -> float:
    """One of its three, from 0 to 1: in percent when it says so."""
    return float(value.removesuffix("%")) / (100 if value.endswith("%") else most)


def _whole(red: float, green: float, blue: float) -> tuple[int, int, int]:
    return min(max(round(red), 0), 255), min(max(round(green), 0), 255), min(max(round(blue), 0), 255)


def colour_at(scale: list[tuple[float, tuple[int, int, int]]], share: float) -> tuple[int, int, int]:
    before, after = scale[0], scale[-1]
    for one, other in zip(scale, scale[1:]):
        if one[0] <= share <= other[0]:
            before, after = one, other
            break
    room = after[0] - before[0]
    way = min(max((share - before[0]) / room, 0.0), 1.0) if room > 0 else 0.0
    red, green, blue = (round(a + (b - a) * way) for a, b in zip(before[1], after[1]))
    return red, green, blue


@dataclass
class Axis:
    said: dict
    kind: str = ""  # linear, log, date or category: known once it has seen what goes on it
    names: dict[str, int] = field(default_factory=dict)  # of a category axis, each with its place
    ends: tuple[float, float] = (0.0, 1.0)  # in its own measure; the first is the greater when it is reversed

    def see(self, values: list) -> None:
        if not self.kind or self.kind == "-":
            asked = self.said.get("type")
            self.kind = asked if asked in ("linear", "log", "date", "category") else _kind_of(values)
            if self.kind == "category":
                self.see(self.said.get("categoryarray") or [])
        if self.kind == "category":
            for name in values:
                self.names.setdefault(str(name), len(self.names))

    def measure(self, values: list) -> Numbers:
        return list(map(_MEASURES.get(self.kind, self._place), values))

    def _place(self, name: object) -> float | None:
        return None if name is None else self.names.get(str(name))

    @property
    def span(self) -> tuple[float, float]:
        """Which part of the figure it covers."""
        low, high = self.said.get("domain") or (0.0, 1.0)
        return min(max(float(low), 0.0), 1.0), min(max(float(high), 0.0), 1.0)

    def settle(self, low: float, high: float) -> None:
        """Its ends, as asked, or those of what is on it."""
        asked = self.said.get("range")
        if isinstance(asked, list) and len(asked) == 2:
            given = [_linear(end) for end in asked] if self.kind in ("log", "category") else self.measure(asked)
            low, high = (end if own is None else own for own, end in zip(given, (low, high)))
        elif str(self.said.get("autorange", "")).endswith("reversed"):
            low, high = high, low
        if not (math.isfinite(low) and math.isfinite(high)):
            raise ValueError("an axis without an end")
        self.ends = (low - 0.5, high + 0.5) if low == high else (low, high)

    def share(self, place: float) -> float:
        """0 at its start, 1 at its end; not much further."""
        low, high = self.ends
        return min(max((place - low) / (high - low), -20.0), 20.0)

    def ticks(self, most: int) -> Ticks:
        low, high = sorted(self.ends)
        places, texts = self.said.get("tickvals"), self.said.get("ticktext")
        if places:
            places = values_of(places)[:_MOST_TICKS]
            wanted = zip(self.measure(places), values_of(texts) or places)
            return [(place, words_of(text)) for place, text in wanted if place is not None and low <= place <= high]
        if self.kind == "category":
            shown = [(float(at), words_of(name)) for name, at in self.names.items() if low <= at <= high]
            return shown[:: math.ceil(len(shown) / (most * 3)) or 1]
        return {"log": log_ticks, "date": date_ticks}.get(self.kind, linear_ticks)(low, high, max(most, 2))


def _kind_of(values: list) -> str:
    seen = [value for value in values[:1000] if value is not None]
    if any(isinstance(value, list) for value in seen):
        raise ValueError("names in several levels")
    texts = [value for value in seen if isinstance(value, str)]
    if not texts:
        return "linear"
    if all(map(_DATE.fullmatch, texts)):
        return "date"
    return "linear" if all(_linear(text) is not None for text in texts) else "category"


def _linear(value: object) -> float | None:
    try:
        return number if math.isfinite(number := float(value)) else None
    except (TypeError, ValueError):
        return None


def _log(value: object) -> float | None:
    number = _linear(value)
    return math.log10(number) if number is not None and number > 0 else None


def _date(value: object) -> float | None:
    if isinstance(value, str):
        try:
            when = datetime.fromisoformat(f"{value}-01" if len(value) == 7 else value)
        except ValueError:
            return None
        return (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp()
    number = _linear(value)
    return None if number is None else number / 1000


_MEASURES: dict[str, Callable[[object], float | None]] = {"linear": _linear, "log": _log, "date": _date}


def template_of(layout: dict, *names: str) -> dict:
    return part(layout, "template", "layout", *names)
