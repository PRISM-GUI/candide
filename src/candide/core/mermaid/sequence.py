"""sequenceDiagram: who says what to whom, in order."""

import re
import textwrap
from dataclasses import dataclass, field

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.model import Step
from candide.core.mermaid.text import one_line, statements, text, without_end

HEADER = re.compile(r"^sequenceDiagram$", re.IGNORECASE)
_ARROW = re.compile(r"<<-->>|<<->>|-->>|->>|-->|->|--x|-x|--\)|-\)")
_PARTICIPANT = re.compile(r"^(?:create\s+)?(?:participant|actor)\s+(?P<who>\S.*)$", re.IGNORECASE)
_NOTE = re.compile(r"^note\s+(?:(?P<side>left|right)\s+of|over)\s+(?P<who>[^:]*):(?P<text>.*)$", re.IGNORECASE)
_FRAME = re.compile(r"^(?P<word>loop|alt|opt|par|critical|break|rect|box)(?:\s+(?P<title>.*))?$", re.IGNORECASE)
_SECTION = re.compile(r"^(?P<word>else|and|option)(?:\s+(?P<title>.*))?$", re.IGNORECASE)
_NUMBERS = re.compile(r"^autonumber(?:\s+(?P<first>\d+)(?:\s+(?P<step>\d+))?|\s+(?P<off>off))?$", re.IGNORECASE)
_LOOKS = re.compile(r"^(?:activate|deactivate|destroy|links?|properties|details|title)(?=\s|:)", re.IGNORECASE)
_FRAME_OF = {"else": "alt", "and": "par", "option": "critical"}
_LIKE_ONE = (_ARROW, _PARTICIPANT, _NOTE, _FRAME, _SECTION, _NUMBERS, _LOOKS, re.compile("^end$", re.IGNORECASE))
_NOTE_WIDTH = 44  # characters


@dataclass
class _Reading:
    b: Builder
    open: list[tuple[str, int]] = field(default_factory=list)  # the frames not ended yet: their word and line
    number: int | None = None  # of the next message
    number_step: int = 1


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: those after the header, numbered."""
    r = _Reading(b)
    for line, stmt in ((line, stmt) for line, raw in lines for stmt in _statements(without_end(raw.strip()))):
        if not any(form(r, stmt, line) for form in _FORMS):
            b.error(line, f"cannot read this line: {stmt!r}")
    for word, line in r.open:
        b.error(line, f'"{word}" is never closed with "end"')


def _statements(line: str) -> list[str]:
    """Those `;` parts, when each reads as one; else the `;` belongs to what is said."""
    parts = statements(line)
    return parts if all(any(form.search(part) for form in _LIKE_ONE) for part in parts) else [line]


def _ignored(r: _Reading, stmt: str, line: int) -> bool:
    return common_line(r.b, stmt, line) or _LOOKS.match(stmt) is not None


def _participant(r: _Reading, stmt: str, line: int) -> bool:
    m = _PARTICIPANT.match(stmt)
    if m is None or _ARROW.search(stmt):
        return False
    name, _, alias = m["who"].partition(" as ")
    r.b.mention(name.partition("@{")[0].strip(), line, text(alias) if alias else None)
    return True


def _note(r: _Reading, stmt: str, line: int) -> bool:
    m = _NOTE.match(stmt)
    who = [name.strip() for name in m["who"].split(",")] if m else []
    if not who or not all(who):
        return False
    for name in who:
        r.b.mention(name, line)
    words = "\n".join(textwrap.fill(part, _NOTE_WIDTH) for part in text(m["text"]).split("\n"))
    r.b.steps.append(Step("note", words, who[0], who[-1], (m["side"] or "over").lower()))
    return True


def _frame(r: _Reading, stmt: str, line: int) -> bool:
    m = _FRAME.match(stmt)
    if m is None:
        return False
    word = m["word"].lower()
    r.open.append((word, line))
    if word != "box":  # a colour behind some participants
        title = "" if word == "rect" else one_line(f"{word} {m['title'] or ''}")
        r.b.steps.append(Step("frame", title))
    return True


def _section(r: _Reading, stmt: str, line: int) -> bool:
    m = _SECTION.match(stmt)
    if m is None or not r.open or r.open[-1][0] != _FRAME_OF[m["word"].lower()]:
        return False
    r.b.steps.append(Step("section", one_line(stmt)))
    return True


def _end(r: _Reading, stmt: str, line: int) -> bool:
    if stmt.lower() != "end":
        return False
    if not r.open:
        r.b.error(line, '"end" without a frame to end')
    elif r.open.pop()[0] != "box":
        r.b.steps.append(Step("end"))
    return True


def _numbers(r: _Reading, stmt: str, line: int) -> bool:
    m = _NUMBERS.match(stmt)
    if m is not None:
        r.number = None if m["off"] else int(m["first"] or 1)
        r.number_step = int(m["step"] or 1)
    return m is not None


def _message(r: _Reading, stmt: str, line: int) -> bool:
    arrow = _ARROW.search(stmt)
    if arrow is None:
        return False
    target, _, words = stmt[arrow.end() :].partition(":")
    source, target = stmt[: arrow.start()].strip(), target.strip().lstrip("+-").strip()  # +, -: activations
    if not source or not target:
        return False
    for name in (source, target):
        r.b.mention(name, line)
    drawn = arrow[0]
    # simplify: a lost message (-x), an async one (-)) and one both ways (<<->>) have a plain head.
    # Upgrade path: those heads in PRISM's Diagram.
    r.b.connect(
        source, target, line,
        label=_numbered(r, one_line(words)),
        style="dashed" if "--" in drawn else "solid",
        head="none" if drawn in ("->", "-->") else "arrow",
    )
    r.b.steps.append(Step("message"))
    return True


def _numbered(r: _Reading, label: str) -> str:
    if r.number is None:
        return label
    number, r.number = r.number, r.number + r.number_step
    return f"{number}. {label}".strip()


_FORMS = (_participant, _note, _frame, _section, _end, _numbers, _ignored, _message)
