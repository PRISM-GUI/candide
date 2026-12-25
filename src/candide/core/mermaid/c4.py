"""C4Context, C4Container, C4Component, C4Dynamic and C4Deployment: people, systems and their parts, in boundaries."""

import re

from candide.core.mermaid.builder import Builder, common_line
from candide.core.mermaid.model import Group
from candide.core.mermaid.text import card_lines, one_line, short_label, text

HEADER = re.compile(r"^C4(?:Context|Container|Component|Deployment)$")
DYNAMIC = re.compile(r"^C4Dynamic$")
DYNAMIC_KIND = "c4dynamic"  # its relations are numbered
MOST_ELEMENTS, MOST_RELATIONS = 200, 400
_MOST_DESCRIBED = 600  # letters
_STATEMENT = re.compile(r"^(?P<word>\w+)\s*\((?P<told>.*)\)\s*(?P<open>\{\s*(?P<close>\})?)?$", re.DOTALL)
_ONE_TOLD = re.compile(r'\s*+(?:\$(?P<name>\w++)\s*+=\s*+)?+(?P<value>"[^"]*+"\s*+|[^,"]*+)(?:,|$)')
_ELEMENT = re.compile(r"^(?P<kind>Person|System|Container|Component)(?P<store>Db|Queue)?(?P<external>_Ext)?$")
_BOUNDARY = re.compile(r"^(?:(?P<kind>Enterprise|System|Container)_)?Boundary$|^(?:Deployment_)?Node(?:_[LR])?$")
_RELATION = re.compile(r"^(?P<both>Bi)?Rel(?P<index>Index)?(?:_(?P<way>Back|Neighbor|U|Up|D|Down|L|Left|R|Right))?$")
_LOOKS = re.compile(r"^(?:Update|update|Lay_|LAYOUT_|SHOW_|HIDE_|Add\w+Tag)")
_STORES = {None: "", "Db": " database", "Queue": " queue"}

Told = dict[str, str]  # each parameter by its name


def read(b: Builder, stmt: str, line: int) -> bool:
    if stmt == "{":  # of the boundary on the line before
        return bool(b.open_groups)
    if stmt == "}":
        _close(b, line)
        return True
    if common_line(b, stmt, line):
        return True
    m = _STATEMENT.match(stmt)
    return m is not None and (_LOOKS.match(m["word"]) is not None or any(form(b, m, line) for form in (_element, _boundary, _relation)))


def _told(said: str, names: tuple[str, ...]) -> Told | None:
    """`names`: those of the parameters in their order, for the ones given without a name."""
    told, at, place = {}, 0, 0
    while at < len(said):
        m = _ONE_TOLD.match(said, at)
        if m is None:
            return None
        name = m["name"] or (names[place] if place < len(names) else "")
        place += not m["name"]
        told[name] = m["value"].strip()
        at = m.end()
    return told if all(told.get(name) for name in names[:2]) else None


def _element(b: Builder, m: re.Match, line: int) -> bool:
    kind = _ELEMENT.match(m["word"])
    inner = kind is not None and kind["kind"] in ("Container", "Component")
    told = _told(m["told"], ("alias", "label", "techn", "descr") if inner else ("alias", "label", "descr")) if kind else None
    if told is None or m["open"]:
        return False
    if len(b.boxes) == MOST_ELEMENTS and _name(told["alias"]) not in b.boxes:
        b.error(line, f"a C4 diagram has at most {MOST_ELEMENTS} elements")
        return True
    box = b.mention(_name(told["alias"]), line, short_label(told["label"]), shape="store" if kind["store"] == "Db" else "card")
    box["members"] = [_kind_line(kind, told.get("techn", "")), *_described(told.get("descr", ""))]
    return True


def _kind_line(kind: re.Match, technology: str) -> str:
    what = ("external " if kind["external"] else "") + kind["kind"].lower() + _STORES[kind["store"]]
    return f"[{what.capitalize()}{': ' if technology else ''}{short_label(technology)}]"


def _described(description: str) -> list[str]:
    return card_lines(text(description[:_MOST_DESCRIBED])) if description.strip('" ') else []


def _boundary(b: Builder, m: re.Match, line: int) -> bool:
    kind = _BOUNDARY.match(m["word"])
    told = _told(m["told"], ("alias", "label", "type")) if kind else None
    if told is None:
        return False
    if len(b.groups) == MOST_ELEMENTS:
        b.error(line, f"a C4 diagram has at most {MOST_ELEMENTS} boundaries")
        return True
    type = short_label(told.get("type", "")) or (kind["kind"] or "").lower()
    b.open_group(_name(told["alias"]), f"{short_label(told['label'])}{f' [{type}]' if type else ''}", line)
    if m["close"]:
        _close(b, line)
    return True


def _close(b: Builder, line: int) -> None:
    group = b.open_groups[-1] if b.open_groups else None
    b.close_group(line, "}", "{")
    if group and _is_empty(b, group):  # nothing would be drawn
        b.groups.remove(group)
        b.mention(group.id, group.line, group.title)


def _is_empty(b: Builder, group: Group) -> bool:
    return not any(box["group"] == group.id for box in b.boxes.values()) and not any(each.parent == group.id for each in b.groups)


def _relation(b: Builder, m: re.Match, line: int) -> bool:
    kind = _RELATION.match(m["word"])
    names = ("from", "to", "label", "techn")
    told = _told(m["told"], ("index", *names) if kind["index"] else names) if kind else None
    if told is None or m["open"] or not told.get("to"):
        return False
    if len(b.arrows) == MOST_RELATIONS:
        b.error(line, f"a C4 diagram has at most {MOST_RELATIONS} relations")
        return True
    source, target = (_name(told[end]) for end in (("to", "from") if kind["way"] == "Back" else ("from", "to")))
    for end in (source, target):
        b.mention(end, line)
    b.connect(source, target, line, label=_relation_label(b, told), both_ways=bool(kind["both"]))
    return True


def _relation_label(b: Builder, told: Told) -> str:
    technology, number = short_label(told.get("techn", "")), f"{len(b.arrows) + 1}. " if b.kind == DYNAMIC_KIND else ""
    return f"{number}{short_label(told.get('label', ''))}{f' [{technology}]' if technology else ''}".strip()


def _name(alias: str) -> str:
    return one_line(alias[:200])
