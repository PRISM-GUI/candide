"""The Build panel's lines: the last run's command, output and summary."""

import pathlib

from candide.core.output import OutputEvent
from candide.plugins.compiler_output import location_of

# simplify: the panel keeps its last lines only, as the console does.
MAX_LINES = 5000


class BuildLog:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def apply(self, event: OutputEvent) -> None:
        if event.kind == "start":
            self.lines = [f"$ {event.title}"]
        elif event.kind == "lines":
            self.lines.extend(event.lines)
        else:
            self.lines.append(event.summary)
        del self.lines[:-MAX_LINES]

    def target(
        self, index: int, build_folder: pathlib.Path, root: pathlib.Path
    ) -> tuple[str, int, int] | None:
        """Where line `index` points (path, 0-based line and column), if it is a compiler message."""
        if not 0 <= index < len(self.lines):
            return None
        return location_of(self.lines[index], build_folder, root)
