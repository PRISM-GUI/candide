import re
from typing import Literal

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


def preamble(
    commands: list[CommandInfo], place: Literal["folder", "worktree"]
) -> str:
    intro = OPENING + ("\n" + WORKTREE if place == "worktree" else "")
    blocks = [intro]
    for prefix, entries in _sections(commands).items():
        lines = [f"## {prefix}", *(_entry(info) for info in entries)]
        if hint := HINTS.get(prefix):
            lines.append(f"Note: {hint}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _sections(commands: list[CommandInfo]) -> dict[str, list[CommandInfo]]:
    sections: dict[str, list[CommandInfo]] = {}
    for info in commands:
        prefix = info.name.split(".", 1)[0]
        sections.setdefault(prefix, []).append(info)
    return sections


def _entry(info: CommandInfo) -> str:
    summary = _first_sentence(info.doc)
    line = f"- {info.name}: {summary}" if summary else f"- {info.name}"
    if info.mutating:
        line += " (asks the user)"
    return line


def _first_sentence(doc: str) -> str:
    text = doc.strip()
    if not text:
        return ""
    paragraph = re.split(r"\n\s*\n", text, maxsplit=1)[0]
    collapsed = " ".join(paragraph.split())
    end = re.search(r"[.!?](?=\s)", collapsed)
    if end is None:
        return collapsed
    return collapsed[: end.start() + 1]
