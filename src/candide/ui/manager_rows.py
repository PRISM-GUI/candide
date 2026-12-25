"""The manager's list: "All projects", then each project and how it is."""

from __future__ import annotations

from pathlib import Path

from prism import icons

from candide.manager.link import Picture
from candide.manager.project_list import Project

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


class ProjectRows:
    """A PRISM TreeSource. A project keeps its node when others come and go: the selection stays on it."""

    def __init__(self) -> None:
        self._nodes: dict[Path, int] = {}
        self._shown: list[tuple[Project, Picture]] = []
        self._at: dict[int, tuple[Project, Picture]] = {}

    def show(self, projects: list[tuple[Project, Picture]]) -> None:
        self._shown = projects
        self._at = {self.node_of(project.folder): (project, picture) for project, picture in projects}

    def node_of(self, folder: Path) -> int:
        return self._nodes.setdefault(folder, len(self._nodes) + 1)

    def at(self, node: int | None) -> Project | None:
        """None for "All projects"."""
        return self._at[node][0] if node in self._at else None

    def root_count(self) -> int:
        return len(self._shown) + 1

    def root_at(self, index: int) -> int:
        return 0 if index == 0 else self.node_of(self._shown[index - 1][0].folder)

    def child_count(self, _node: int) -> int:
        return 0

    def child_at(self, _node: int, index: int) -> int:
        raise IndexError(index)

    def has_children(self, _node: int) -> bool:
        return False

    def label(self, node: int) -> str:
        return self._at[node][0].name if node in self._at else ALL

    def note(self, node: int) -> str:
        if node in self._at:
            picture = self._at[node][1]
            return picture.how + ("  auto-approves" if picture.auto else "")
        waiting = sum(len(picture.questions) for _project, picture in self._shown)
        return f"{waiting} question{'s' if waiting > 1 else ''}" if waiting else ""

    def icon(self, node: int) -> str:
        return _LOOKS.get(self._at[node][1].how, _QUIET)[0] if node in self._at else icons.comment_discussion

    def tone(self, node: int) -> str | None:
        return _LOOKS.get(self._at[node][1].how, _QUIET)[1] if node in self._at else None
