"""classDiagram."""

import re

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.text import IDENT, one_line, shape_label, statements, text

HEADER = re.compile(r"^classDiagram(?:-v2)?$")
_NAME = rf"(?:{IDENT}|`[^`]+`)(?:~[^~]*~)?"  # `Name~T~` is Name<T>
_CLASS = re.compile(
    rf'^class\s+(?P<id>{_NAME})\s*(?P<shape>\["[^"]*"\])?\s*(?:<<(?P<note>[^>]+)>>)?(?::::[\w-]+)?\s*(?:\{{(?P<body>[^{{}}]*)(?P<close>\}})?)?$'
)
_MEMBER = re.compile(rf"^(?P<id>{_NAME})\s*:\s*(?P<member>.+)$")
_ANNOTATION = re.compile(rf"^<<(?P<note>[^>]+)>>\s*(?P<id>{_NAME})$")
_NAMESPACE = re.compile(r"^namespace\s+(?P<id>[\w.]+)\s*\{$")
_NOTE = re.compile(rf'^note\s+(?:for\s+(?P<id>{_NAME})\s+)?"(?P<note>[^"]*)"$')
_RELATION = re.compile(
    rf'^(?P<left>{_NAME})\s*(?:"(?P<few>[^"]*)")?\s*(?P<lhead><\||\*|o(?=[-.])|<)?(?P<line>--|\.\.)'
    rf'(?P<rhead>\|>|\*|o(?=[\s"])|>)?\s*(?:"(?P<many>[^"]*)")?\s*(?P<right>{_NAME})(?:\s*:\s*(?P<label>.*))?$'
)
# The end a sign sits at -> its kind and head. `<|` and `<` point at that end; a diamond is at the owner's.
_ENDS = {
    "<|": ("extends", "triangle"), "|>": ("extends", "triangle"), "<": ("uses", "arrow"), ">": ("uses", "arrow"),
    "*": ("owns", "diamond"), "o": ("has", "open_diamond"),
}
_OWNERS = ("*", "o")


def read(b: Builder, stmt: str, line: int) -> bool:
    if b.open_block:
        _body(b, stmt)
        return True
    if stmt == "}":
        b.close_group(line, "}", "namespace")
        return True
    return common_line(b, stmt, line) or any(form(b, stmt, line) for form in (_class, _namespace, _notes, _relation, _member))


def _id(name: str) -> str:
    return name.partition("~")[0].strip("`")


def _class(b: Builder, stmt: str, line: int) -> bool:
    m = _CLASS.match(stmt)
    if m is None:
        return False
    box = b.mention(_id(m["id"]), line, shape_label(m["shape"]) if m["shape"] else None)
    if m["note"]:
        box["members"].append(f"<<{m['note']}>>")
    box["members"] += map(_member_text, statements(m["body"] or ""))
    if m["body"] is not None and not m["close"]:
        b.open_block = (box["id"], line)
    return True


def _body(b: Builder, stmt: str) -> None:
    if stmt.startswith("%%"):
        return
    closes = stmt.endswith("}") and "{" not in stmt
    if member := stmt.removesuffix("}").strip() if closes else stmt:
        b.boxes[b.open_block[0]]["members"].append(_member_text(member))
    if closes:
        b.open_block = None


def _member_text(raw: str) -> str:
    """`List~int~ items` is `List<int> items`."""
    return re.sub(r"~([^~]*)~", r"<\1>", raw.strip())


def _member(b: Builder, stmt: str, line: int) -> bool:
    m = _MEMBER.match(stmt)
    if m is not None:
        b.mention(_id(m["id"]), line)["members"].append(_member_text(m["member"]))
    return m is not None


def _namespace(b: Builder, stmt: str, line: int) -> bool:
    m = _NAMESPACE.match(stmt)
    if m is not None:
        b.open_group(m["id"], m["id"], line)
    return m is not None


def _notes(b: Builder, stmt: str, line: int) -> bool:
    if m := _ANNOTATION.match(stmt):
        b.mention(_id(m["id"]), line)["members"].append(f"<<{m['note']}>>")
    elif m := _NOTE.match(stmt):
        if m["id"]:  # a note of the whole diagram has no box to sit in
            b.mention(_id(m["id"]), line)["members"] += text(m["note"]).split("\n")
    return m is not None


def _relation(b: Builder, stmt: str, line: int) -> bool:
    m = _RELATION.match(stmt)
    if m is None:
        return False
    left, right = _id(m["left"]), _id(m["right"])
    b.mention(left, line)
    b.mention(right, line)
    sign = m["lhead"] or m["rhead"]
    kind, head = _ENDS.get(sign, ("uses", "none"))
    points_left = m["lhead"] is not None and sign not in _OWNERS or m["lhead"] is None and sign in _OWNERS
    source, target = (right, left) if points_left else (left, right)
    count = f"{m['few'] or ''} : {m['many'] or ''}" if m["few"] or m["many"] else ""
    label = " ".join(part for part in (one_line(m["label"] or ""), count) if part)
    b.connect(source, target, line, kind=kind, style="dashed" if m["line"] == ".." else "solid", head=head, label=label)
    return True
