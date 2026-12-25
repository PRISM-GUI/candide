"""requirementDiagram: requirements, the elements that meet them, and what links the ones to the others."""

import re

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.text import one_line

HEADER = re.compile(r"^requirementDiagram$")
_NAME = r'(?:"[^"\n]+"|\w+(?:[-.]\w+)*)'
_KINDS = {
    "requirement": "requirement", "functionalrequirement": "functional requirement", "interfacerequirement": "interface requirement",
    "performancerequirement": "performance requirement", "physicalrequirement": "physical requirement", "designconstraint": "design constraint",
    "element": "element",
}  # fmt: skip
_FIELDS = {"id": "id", "text": "", "risk": "risk", "verifymethod": "verified by", "type": "type", "docref": "document"}
_LINKS = "contains|copies|derives|satisfies|verifies|refines|traces"
_OPENS = re.compile(rf"^(?P<kind>{'|'.join(_KINDS)})\s+(?P<name>{_NAME})\s*(?::::[\w,-]+)?\s*\{{\s*(?P<close>\}})?$", re.IGNORECASE)
_FIELD = re.compile(rf"^(?P<field>{'|'.join(_FIELDS)})\s*:\s*(?P<value>\S.*)$", re.IGNORECASE)
_TO = re.compile(rf"^(?P<source>{_NAME})\s+-\s+(?P<link>{_LINKS})\s+->\s+(?P<target>{_NAME})$", re.IGNORECASE)
_FROM = re.compile(rf"^(?P<target>{_NAME})\s+<-\s+(?P<link>{_LINKS})\s+-\s+(?P<source>{_NAME})$", re.IGNORECASE)


def read(b: Builder, stmt: str, line: int) -> bool:
    if b.open_block:
        return _field(b, stmt)
    return common_line(b, stmt, line) or stmt.startswith("class ") or _opens(b, stmt, line) or _links(b, stmt, line)


def _opens(b: Builder, stmt: str, line: int) -> bool:
    m = _OPENS.match(stmt)
    if m is None:
        return False
    box = _box(b, m["name"], line)
    box["members"].append(f"<<{_KINDS[m['kind'].lower()]}>>")
    if not m["close"]:
        b.open_block = (box["id"], line)
    return True


def _field(b: Builder, stmt: str) -> bool:
    if stmt == "}":
        b.open_block = None
    elif m := _FIELD.match(stmt):
        said = _FIELDS[m["field"].lower()]
        b.boxes[b.open_block[0]]["members"].append(f"{said}: {one_line(m['value'])}" if said else one_line(m["value"]))
    else:
        return stmt.startswith("%%")
    return True


def _links(b: Builder, stmt: str, line: int) -> bool:
    m = _TO.match(stmt) or _FROM.match(stmt)
    if m is not None:
        source, target = (_box(b, m[end], line)["id"] for end in ("source", "target"))
        b.connect(source, target, line, label=m["link"].lower(), style="solid" if m["link"].lower() == "contains" else "dashed")
    return m is not None


def _box(b: Builder, name: str, line: int) -> dict:
    return b.mention(name.strip('"'), line)
