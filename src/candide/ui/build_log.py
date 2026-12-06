"""The Build panel's lines: the last run's command, output and summary."""

import pathlib

from candide.core.output import OutputEvent
from candide.plugins.compiler_output import location_of

# simplify: the panel keeps its last lines only, as the console does.
MAX_LINES = 5000


class BuildLog:
    """A panel's rows, each a (text, tone)."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str]] = []

    @property
    def lines(self) -> list[str]:
        return [text for text, _tone in self.rows]

    def apply(self, event: OutputEvent) -> None:
        if event.kind == "start":
            self.rows = [(f"$ {event.title}", "muted")]
        elif event.kind == "lines":
            self.rows.extend((line, "normal") for line in event.lines)
        else:
            self.rows.append((event.summary, event.tone))
        del self.rows[:-MAX_LINES]

    def target(
        self, index: int, build_folder: pathlib.Path, root: pathlib.Path
    ) -> tuple[str, int, int] | None:
        """Where line `index` points (path, 0-based line and column), if it is a compiler message."""
        if not 0 <= index < len(self.rows):
            return None
        return location_of(self.rows[index][0], build_folder, root)
