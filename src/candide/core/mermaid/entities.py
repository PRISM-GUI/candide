"""erDiagram."""

import re

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.text import one_line, text

HEADER = re.compile(r"^erDiagram$")
_NAME = r'(?:[\w.]+(?:-[\w.]+)*|"[^"]+")'
_ALIAS = r'(?:\[(?P<title>"[^"]*"|[^\]]*)\])?'
_LEFT = {"||": "1", "|o": "0..1", "}o": "0..*", "}|": "1..*"}
_RIGHT = {"||": "1", "o|": "0..1", "o{": "0..*", "|{": "1..*"}
_RELATION = re.compile(
    rf"^(?P<a>{_NAME})\s*(?P<left>{'|'.join(map(re.escape, _LEFT))})(?P<line>--|\.\.)"
    rf"(?P<right>{'|'.join(map(re.escape, _RIGHT))})\s*(?P<b>{_NAME})(?:\s*:\s*(?P<label>.*))?$"
)
_ENTITY = re.compile(rf"^(?P<id>{_NAME})\s*{_ALIAS}\s*(?:\{{(?P<body>[^{{}}]*)(?P<close>\}})?)?$")
_ATTRIBUTE = re.compile(r'(?<![^\s;"])[^\s;"]++\s++[^\s;"]++(?:[\s,]+[PFU]K\b)*(?:\s*"[^"]*")?')  # one of several on a line


def read(b: Builder, stmt: str, line: int) -> bool:
    if b.open_block:
        _attribute(b, stmt)
        return True
    return common_line(b, stmt, line) or _relation(b, stmt, line) or _entity(b, stmt, line)


def _id(name: str) -> str:
    return name.strip('"')


def _attribute(b: Builder, stmt: str) -> None:
    if stmt.startswith("%%"):
        return
    if attribute := stmt.removesuffix("}").strip():
        _add_attribute(b.boxes[b.open_block[0]], attribute)
    if stmt.endswith("}"):
        b.open_block = None


def _add_attribute(box: dict, stmt: str) -> None:
    """`string name PK "the full name"`, a line of the entity's card."""
    fields, quote, comment = stmt.partition('"')
    box["members"].append(f"{fields.strip()} — {text(comment.rstrip(quote))}" if quote else fields.strip())


def _relation(b: Builder, stmt: str, line: int) -> bool:
    m = _RELATION.match(stmt)
    if m is None:
        return False
    source, target = (b.mention(_id(m[end]), line)["id"] for end in ("a", "b"))
    label = f"{one_line(m['label'] or '')} ({_LEFT[m['left']]} : {_RIGHT[m['right']]})".strip()
    b.connect(source, target, line, style="dashed" if m["line"] == ".." else "solid", head="none", label=label)
    return True


def _entity(b: Builder, stmt: str, line: int) -> bool:
    m = _ENTITY.match(stmt)
    if m is None:
        return False
    box = b.mention(_id(m["id"]), line, text(m["title"]) if m["title"] else None)
    for attribute in _ATTRIBUTE.findall(m["body"] or ""):
        _add_attribute(box, attribute)
    if m["body"] is not None and not m["close"]:
        b.open_block = (box["id"], line)
    return True
