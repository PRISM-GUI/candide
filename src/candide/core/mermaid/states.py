"""stateDiagram, stateDiagram-v2."""

import re

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.text import one_line, text

HEADER = re.compile(r"^stateDiagram(?:-v2)?$")
_ID = r"\w+(?:[-.]\w+)*"
_END = rf"(?:\[\*\]|{_ID})(?::::[\w-]+)?"
_TRANSITION = re.compile(rf"^(?P<source>{_END})\s*-->\s*(?P<target>{_END})(?:\s*:\s*(?P<label>.+))?$")
_STATE = re.compile(
    rf'^state\s+(?:"(?P<title>[^"]*)"\s+as\s+)?(?P<id>{_ID})\s*(?:<<(?P<mark>\w+)>>)?\s*(?P<open>\{{)?$'
)
_DESCRIPTION = re.compile(rf"^(?P<id>{_ID})\s*:\s*(?P<text>.+)$")
_NOTE = re.compile(rf"^note\s+(?:left|right)\s+of\s+(?P<id>{_ID})(?:\s*:\s*(?P<text>.+))?$")
_ALONE = re.compile(rf"^(?P<id>{_ID})(?::::[\w-]+)?$")


def read(b: Builder, stmt: str, line: int) -> bool:
    if b.open_block:
        _note_line(b, stmt)
        return True
    if stmt == "}":
        b.close_group(line, "}", "state ... {")
        return True
    if stmt == "--" or stmt.startswith("class ") or common_line(b, stmt, line):  # `--`: regions side by side
        return True
    return any(form(b, stmt, line) for form in (_transition, _state, _note, _description, _alone))


def _end(b: Builder, name: str, line: int, *, starts: bool) -> str:
    """The box a transition's end names: `[*]` is its group's start on the left, its end on the right."""
    id = name.partition(":::")[0]
    if id != "[*]":
        return b.mention(id, line)["id"]
    word = "start" if starts else "end"
    return b.mention(f"{b.group or ''}[*]{word}", line, word, shape="terminal")["id"]


def _transition(b: Builder, stmt: str, line: int) -> bool:
    m = _TRANSITION.match(stmt)
    if m is None:
        return False
    source, target = _end(b, m["source"], line, starts=True), _end(b, m["target"], line, starts=False)
    b.connect(source, target, line, label=one_line(m["label"] or ""))
    return True


def _state(b: Builder, stmt: str, line: int) -> bool:
    m = _STATE.match(stmt)
    if m is None:
        return False
    if m["open"]:
        b.open_group(m["id"], one_line(m["title"] or m["id"]), line)
        return True
    label = text(m["title"]) if m["title"] else m["mark"]  # <<choice>>, <<fork>>, <<join>>
    b.mention(m["id"], line, label, shape="decision" if m["mark"] == "choice" else "card")
    return True


def _note(b: Builder, stmt: str, line: int) -> bool:
    m = _NOTE.match(stmt)
    if m is None:
        return False
    box = b.mention(m["id"], line)
    if m["text"]:
        box["members"] += text(m["text"]).split("\n")
    else:
        b.open_block = (box["id"], line)
    return True


def _note_line(b: Builder, stmt: str) -> None:
    if stmt == "end note":
        b.open_block = None
    else:
        b.boxes[b.open_block[0]]["members"] += text(stmt).split("\n")


def _description(b: Builder, stmt: str, line: int) -> bool:
    m = _DESCRIPTION.match(stmt)
    if m is None:
        return False
    box = b.mention(m["id"], line)
    if box["shaped"]:
        box["members"] += text(m["text"]).split("\n")
    else:
        b.mention(m["id"], line, text(m["text"]))
    return True


def _alone(b: Builder, stmt: str, line: int) -> bool:
    m = _ALONE.match(stmt)
    if m is not None:
        b.mention(m["id"], line)
    return m is not None
