"""The manager's list, a tree: the whole chat, then the manager with its projects under it, and under each project
the other agents at work there. Each row opens its chat, and says how its agent is."""

from __future__ import annotations

from dataclasses import dataclass

from prism import icons

ALL = "All projects"
_LOOKS = {  # icon, tone
    "asks you": (icons.question, "warning"),
    "working": (icons.loading, "info"),
    "starting": (icons.loading, "muted"),
    "idle": (icons.pass_, "added"),
    "not answering": (icons.error, "error"),
    "not trusted": (icons.error, "warning"),
}
_QUIET = (icons.circle_large, "muted")


@dataclass(frozen=True)
class Row:
    key: str  # of its chat
    label: str
    how: str  # as a project's Picture has it; "" for the whole chat
    note: str = ""
    parent: str | None = None  # the key of the row it is under
    icon: str | None = None  # else that of how it is
    lead: bool = False  # the manager's: its label in bold, of the accent's tone


def looks(how: str) -> tuple[str, str | None]:
    """The icon and the tone of a row in that state."""
    return _LOOKS.get(how, _QUIET) if how else (icons.comment_discussion, None)


class ProjectRows:
    """A PRISM TreeSource. A row keeps its node when others come and go: the selection stays on it."""

    def __init__(self) -> None:
        self._nodes: dict[str, int] = {}
        self._rows: dict[int, Row] = {}
        self._under: dict[str | None, list[int]] = {}

    def show(self, rows: list[Row]) -> None:
        """Those under another come after it."""
        self._rows = {self.node_of(row.key): row for row in rows}
        self._under = {}
        for node, row in self._rows.items():
            parent = row.parent if row.parent is None or self._nodes.get(row.parent) in self._rows else None
            self._under.setdefault(parent, []).append(node)

    def node_of(self, key: str) -> int:
        return self._nodes.setdefault(key, len(self._nodes))

    def key_of(self, node: int | None) -> str | None:
        row = self._rows.get(node)
        return row.key if row is not None else None

    def row(self, key: str) -> Row | None:
        return self._rows.get(self._nodes.get(key))

    def root_count(self) -> int:
        return len(self._under.get(None, []))

    def root_at(self, index: int) -> int:
        return self._under[None][index]

    def child_count(self, node: int) -> int:
        return len(self._children(node))

    def child_at(self, node: int, index: int) -> int:
        return self._children(node)[index]

    def has_children(self, node: int) -> bool:
        return bool(self._children(node))

    def parent(self, node: int) -> int | None:
        """The node it is under, None for a row at the top."""
        row = self._rows.get(node)
        under = self._nodes.get(row.parent) if row is not None and row.parent is not None else None
        return under if under in self._rows else None

    def _children(self, node: int) -> list[int]:
        row = self._rows.get(node)
        return self._under.get(row.key, []) if row is not None else []

    def label(self, node: int) -> str:
        return self._rows[node].label if node in self._rows else ""

    def note(self, node: int) -> str:
        return self._rows[node].note if node in self._rows else ""

    def icon(self, node: int) -> str:
        row = self._rows.get(node)
        return (row.icon or looks(row.how)[0]) if row is not None else _QUIET[0]

    def bold(self, node: int) -> bool:
        row = self._rows.get(node)
        return row is not None and row.lead

    def label_tone(self, node: int) -> str | None:
        return "info" if self.bold(node) else None

    def tone(self, node: int) -> str | None:
        row = self._rows.get(node)
        return looks(row.how)[1] if row is not None else None
