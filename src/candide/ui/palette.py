"""The command palette: the quick-open popup with a query starting with ">"."""

from candide.core.commands import CommandInfo

PROMPT = ">"
_WIDTH = 80


def runnable(infos: list[CommandInfo]) -> list[CommandInfo]:
    """The commands a palette can run: those needing no argument."""
    return [info for info in infos if not info.schema.get("required")]


def command_query(query: str) -> str | None:
    """The command search in `query`, or None when it searches files."""
    return query[len(PROMPT) :] if query.startswith(PROMPT) else None


def label(info: CommandInfo, key: str = "") -> str:
    first = info.doc.strip().splitlines()[0] if info.doc.strip() else ""
    text = f"{info.name} — {first}" if first else info.name
    return f"{text}  ({key})" if key else text


def summary(result) -> str:
    """One status-bar line for what a command returned."""
    if result is None:
        return "done"
    if isinstance(result, list):
        if not result:
            return "no results"
        return f"{len(result)} result{'s' if len(result) > 1 else ''}"
    lines = str(result).splitlines()
    line = lines[0] if lines else ""
    return line if len(line) <= _WIDTH else line[: _WIDTH - 1] + "…"
