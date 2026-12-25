"""The formulas and the Mermaid diagrams in a Markdown text, made into pictures whose address holds what they are: whoever loads
the page's pictures draws them (ui/page_drawings.py), and until then, or when that fails, their words show."""

from __future__ import annotations

import base64
import dataclasses
import functools
import re
from collections.abc import Callable

from candide.core.formula_pictures import FORMULA
from candide.core.formulas import escaped, hides_words, in_line, picture
from candide.core.mermaid import parse

DIAGRAM = FORMULA.replace("formula", "diagram", 1)  # begins the address of one
_MOST_LETTERS = 20_000  # of a diagram drawn in a page
_MOST_PARTS = 300  # its boxes and arrows
_LONGEST_LABEL = 400  # letters: a card shows a few lines of one

_IN_BLOCK = re.compile(r"[ \t>]*(?:`{3,}|~{3,})[ \t]*(?P<kind>math|mermaid)\b[^\n]*\n(?P<text>.*?)\n?[ \t>]*(?P<end>`{3,}|~{3,})?", re.DOTALL)
_UNSEEN = re.compile(
    r"%%[^\n]*|(?<=mermaid\n)[ \t>]*---[ \t]*\n.*?\n[ \t>]*---[ \t]*$|^[ \t>]*(?:click|links?|accTitle|accDescr)\b(?:[ \t]*\{[^}]*\}|[^\n]*)",
    re.DOTALL | re.MULTILINE,
)
_QUOTED = re.compile(r"^[ \t]*(?:>[ \t]?)+", re.MULTILINE)
# It begins a line of its own, whatever is above.
_BEFORE = re.compile(rf"(?<=\S)(\n[ \t>]*(?:\[!\[[^\n]*\]\({DIAGRAM}|!\[[^\n]*\]\({FORMULA}(?!\.)))")
_PART = re.compile(
    r"(?<!\\)\$`(?P<ticked>[^`\n]+)`\$"  # https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/writing-mathematical-expressions
    r"|(?P<code>^(?P<lead>[ \t>]*)(?P<fence>`{3,}|~{3,}).*?(?:^[ \t>]*(?P=fence)|\Z)|(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)|\\\$)"
    r"|\$\$(?P<shown>(?:(?!\n[ \t]*\n).)+?)\$\$"
    r"|(?P<named>\\begin\{(?P<kind>equation|align|gather|eqnarray)\*?\}.+?\\end\{(?P=kind)\*?\})"
    r"|(?<![\w$])\$(?P<inside>(?=\S)[^$`\n]*?[^\s$`\\])\$(?!\w)|(?<![A-Za-z$])\$(?P<sure>[^$`\n]*[\\^][^$`\n]*)\$(?!\d)",
    re.DOTALL | re.MULTILINE,
)


def with_drawings(markdown: str, escaped: Callable[[str], str] = escaped, *, theirs: bool = False) -> str:
    """Other code is left alone. The lines of the text are as many as before: a page follows its editor by them.
    `theirs`: written by somebody else; what would be drawn without all it says stays as it is written, since an agent
    may be given that text, and the user is to see the same."""

    def said(found: re.Match) -> str:
        if found["code"]:
            return _block(found, escaped, theirs) or found[0]
        whole = found["shown"] or found["named"]
        latex = whole or found["inside"] or found["sure"] or found["ticked"]
        if theirs and hides_words(latex):
            return found[0]
        return in_line(latex, escaped) if whole is None else picture(latex, escaped) + _lines_of(found)

    if not any(sign in markdown for sign in ("$", "\\begin", "math", "mermaid")):
        return markdown
    return _BEFORE.sub(r"  \1", _PART.sub(said, markdown))


def _block(found: re.Match, escaped: Callable[[str], str], theirs: bool) -> str | None:
    """A fenced one, as a picture; None for other code, and what cannot be drawn."""
    block = _IN_BLOCK.fullmatch(found["code"] or "")
    if block is None:
        return None
    text = _QUOTED.sub("", block["text"]) if ">" in found["lead"] else block["text"]
    if block["kind"] == "math":
        return None if theirs and hides_words(text) else found["lead"] + picture(text, escaped) + _lines_of(found)
    if block["end"] is None or (kind := _kind_of(text)) is None:  # without an end it is still being written
        return None
    if theirs and not _shows_all(text):
        return None
    address = DIAGRAM + base64.urlsafe_b64encode(text.encode("utf-8", "replace")).decode()
    return f"{found['lead']}[![{escaped(kind)} diagram]({address})]({address})" + _lines_of(found)


def _lines_of(found: re.Match) -> str:
    return "  " + "\n" * found[0].count("\n")


@functools.lru_cache(maxsize=500)
def _kind_of(text: str) -> str | None:
    """What a diagram is; None for one a page does not draw."""
    if len(text) > _MOST_LETTERS:
        return None
    parsed = parse(text)
    labels = [*(each.label for each in (*parsed.boxes, *parsed.arrows)), *(group.title for group in parsed.groups), *(step.text for step in parsed.steps)]
    if parsed.errors or len(labels) > _MOST_PARTS or any(len(label) > _LONGEST_LABEL for label in labels):
        return None
    return parsed.kind


# Mermaid's own words, and those of the looks asked for.
_SYNTAX = frozenset(
    "graph flowchart subgraph end direction default elk dagre sequencediagram participant actor create destroy box activate deactivate note over"
    " left right loop alt else opt par and critical option break rect autonumber as class classdiagram namespace statediagram state erdiagram"
    " pie showdata title gantt dateformat axisformat tickinterval section done active crit milestone after until excludes weekends weekday"
    " journey quadrantchart xychart beta axis bar line mindmap root timeline gitgraph commit branch checkout switch merge cherry pick tag type"
    " normal reverse highlight order id block columns space architecture group service junction in kanban packet sankey radar curve treemap"
    " requirementdiagram requirement text risk verifymethod element docref satisfies traces contains derives refines verifies copies"
    " classdef linkstyle style fill stroke width dasharray color font size weight bold italic opacity none solid white black yyyy quot amp nbsp br"
    " interpolate basis linear cardinal step stadium circle rounded diamond hex cyl label shape".split()
)
_WORD = re.compile(r"[^\W_]+")
_NOT_DRAWN = {"id", "source", "target", "group", "parent", "from_group", "to_group", "anchor", "icon", "axis_format", "form", "colours", "coloured_as", "aligned"}
_LOOK_NAME = re.compile(r"classDef\s+([\w-]+)")
_LONGEST_NAME, _MOST_IN_NAME = 30, 3  # letters and words: one of more is a sentence nobody sees


@functools.lru_cache(maxsize=500)
def _shows_all(text: str) -> bool:
    """Whether each word written is in the drawing, is Mermaid's own, or is in the short name of a box. What the reader passes
    over (comments, links, descriptions, whatever a later Mermaid has) may be words meant for an agent alone."""
    parsed = parse(text)
    shown, names = set(), {found[1] for found in _LOOK_NAME.finditer(text)}
    left: list[tuple[str, object]] = [("", dataclasses.asdict(parsed))]
    while left:
        field, value = left.pop()
        if isinstance(value, dict):
            left += value.items()
        elif isinstance(value, (list, tuple)):
            left += [(field, each) for each in value]
        elif isinstance(value, str):
            names.add(value) if field in _NOT_DRAWN else shown.update(_words(value))
    if any(not (words := _words(name)) <= shown and (len(name) > _LONGEST_NAME or len(words) > _MOST_IN_NAME) for name in names):
        return False
    known = shown.union(_SYNTAX, *map(_words, names))
    return all(word in known or len(word) <= 2 or _NUMBER.fullmatch(word) for word in _words(text))


_NUMBER = re.compile(r"\d+(?:px|em|pt|ms|min|[smhdwy])?|\d*t\d+|(?=[a-f]*\d|[a-f]{3}$)(?:[0-9a-f]{3}|[0-9a-f]{6})")  # with its unit; a time; a colour


def _words(text: str) -> set[str]:
    return {word.lower() for word in _WORD.findall(text)}


def without_unseen(markdown: str) -> str:
    """The text without what a drawn diagram does not show: its comments, settings, links and descriptions."""

    def kept(found: re.Match) -> str:
        block = _IN_BLOCK.fullmatch(found["code"] or "")
        return _UNSEEN.sub("", found[0]) if block is not None and block["kind"] == "mermaid" else found[0]

    return _PART.sub(kept, markdown) if "mermaid" in markdown else markdown


def diagram_at(address: str) -> str:
    """The text of the diagram; ValueError when the address holds none."""
    try:
        return base64.urlsafe_b64decode(address.removeprefix(DIAGRAM)).decode()
    except ValueError as error:
        raise ValueError("it holds no diagram") from error
