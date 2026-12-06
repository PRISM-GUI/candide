"""The Build panel's lines: the last run's command, output and summary."""

import pathlib
import re

from candide.core.output import OutputEvent
from candide.plugins.compiler_output import location_of

# simplify: the panel keeps its last lines only, as the console does.
MAX_LINES = 5000


_FAILED_EXIT = re.compile(r"exited with code (?!0$)\d+$")


def _finish_tone(summary: str) -> str:
    return "error" if _FAILED_EXIT.fullmatch(summary) else "muted"


class BuildLog:
    """`tones` run alongside `lines`; only the Run panel shows them."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.tones: list[str] = []

    def apply(self, event: OutputEvent) -> None:
        if event.kind == "start":
            self.lines, self.tones = [f"$ {event.title}"], ["muted"]
        elif event.kind == "lines":
            self.lines.extend(event.lines)
            self.tones.extend(["normal"] * len(event.lines))
        else:
            self.lines.append(event.summary)
            self.tones.append(_finish_tone(event.summary))
        del self.lines[:-MAX_LINES], self.tones[:-MAX_LINES]

    def rows(self) -> list[tuple[str, str]]:
        return list(zip(self.lines, self.tones))

    def target(
        self, index: int, build_folder: pathlib.Path, root: pathlib.Path
    ) -> tuple[str, int, int] | None:
        """Where line `index` points (path, 0-based line and column), if it is a compiler message."""
        if not 0 <= index < len(self.lines):
            return None
        return location_of(self.lines[index], build_folder, root)
