from candide.core.commands import CommandInfo

OPENING = (
    "You are working in Candide, an IDE whose tools are available as MCP tools "
    "named `candide`."
)
WORKTREE = (
    "You are working in a git worktree on this session's own branch; the user "
    "merges it into their branch when you are done."
)

HINTS = {
    "meson": (
        "Configure, build and test with the meson.* tools, not by running meson or ninja "
        "yourself: their results show in the user's Build panel."
    ),
    "diagram": (
        'To show a design, draw it with diagram.show (Mermaid flowchart or classDiagram); '
        'link boxes to code with click Id "path#symbol".'
    ),
    "graph": (
        "To find callers, callees or a module's dependencies, ask the graph.* tools before "
        "searching text."
    ),
    "git": "Leave commits to the user unless asked.",
}


def preamble(commands: list[CommandInfo], place: str) -> str:
    lines = [OPENING]
    if place == "worktree":
        lines.append(WORKTREE)
    for prefix, entries in _sections(commands).items():
        lines.append(f"{prefix}:")
        lines.extend(_entry(info) for info in entries)
        if hint := HINTS.get(prefix):
            lines.append(hint)
    return "\n".join(lines)


def _entry(info: CommandInfo) -> str:
    doc = _first_line(info.doc)
    return f"{info.name}: {doc}" if doc else info.name


def _sections(commands: list[CommandInfo]) -> dict[str, list[CommandInfo]]:
    sections: dict[str, list[CommandInfo]] = {}
    for info in commands:
        prefix = info.name.split(".", 1)[0]
        sections.setdefault(prefix, []).append(info)
    return sections


def _first_line(doc: str) -> str:
    return doc.strip().partition("\n")[0].strip()
