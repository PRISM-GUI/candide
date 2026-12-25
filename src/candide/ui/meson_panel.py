"""The Meson panel's data: the active build folder's options as an editable table, and its
targets as rows that build when activated. Plain PRISM sources, no window."""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Sequence

from candide.plugins.build_model import BuildModel, Option, Target, option_text
from candide.plugins.cmake_dependencies import Dependency
from candide.ui import panel_icons

LIBRARY = "\U0000EB9C"
_COLUMNS = ("Option", "Value")  # a side panel has no room for more
_VALUE = _COLUMNS.index("Value")
# The project's own options first, then the ones people change most.
_SECTIONS = ("user", "core", "base", "compiler", "backend", "test", "directory")
_BOOLEANS = ("true", "false")


def _section_rank(option: Option) -> tuple[bool, int, str, str]:
    """Meson files a subproject's options ("fmt:tests") under "user" too: they go last."""
    rank = _SECTIONS.index(option.section) if option.section in _SECTIONS else len(_SECTIONS)
    return ":" in option.name, rank, option.section, option.name


def _accepts(option: Option, text: str) -> bool:
    if option.type == "boolean":
        return text in _BOOLEANS
    return not option.choices or text in option.choices


class OptionsTable:
    """A PRISM TableSource; an accepted edit goes to `configure(name, value)`."""

    def __init__(self, configure: Callable[[str, str], None] | None = None):
        self.configure = configure
        self._options: list[Option] = []

    def show(self, options: Sequence[Option]) -> None:
        self._options = sorted(options, key=_section_rank)

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._options)

    def header(self, col: int) -> str:
        return _COLUMNS[col]

    def cell_text(self, row: int, col: int) -> str:
        option = self._options[row]
        return (option.name, option_text(option))[col]

    def about(self, row: int) -> str:
        """What the option is for, as the project says it."""
        option = self._options[row] if row < len(self._options) else None
        return f"{option.name}: {option.description}" if option is not None and option.description else ""

    def editable(self, col: int) -> bool:
        return col == _VALUE

    def cell_check(self, row: int, col: int) -> bool | None:
        option = self._options[row]
        return bool(option.value) if col == _VALUE and option.type == "boolean" else None

    def cell_choices(self, row: int, col: int) -> list[str] | None:
        option = self._options[row]
        return list(option.choices) if col == _VALUE and option.type in ("combo", "feature") and option.choices else None

    def set_cell(self, row: int, col: int, text: str) -> bool:
        option = self._options[row]
        if col != _VALUE or self.configure is None or not _accepts(option, text):
            return False
        self.configure(option.name, text)
        return True


class Items:
    """A flat PRISM TreeSource whose rows each do something when activated."""

    def __init__(self) -> None:
        self._labels: list[str] = []
        self._actions: list[Callable[[], None]] = []

    def show(self, labels: Sequence[str], actions: Sequence[Callable[[], None]]) -> None:
        self._labels, self._actions = list(labels), list(actions)

    def root_count(self) -> int:
        return len(self._labels)

    def root_at(self, index: int) -> int:
        return index

    def child_count(self, node: int) -> int:
        return 0

    def child_at(self, node: int, index: int) -> int:
        raise IndexError(index)

    def has_children(self, node: int) -> bool:
        return False

    def label(self, node: int) -> str:
        return self._labels[node]

    def activate(self, node: int) -> None:
        if 0 <= node < len(self._actions):
            self._actions[node]()


class Rows(Items):
    """`Items` with an icon and a muted note."""

    def __init__(self) -> None:
        super().__init__()
        self._notes: list[str] = []
        self._icons: list[str] = []

    def show_noted(self, rows, actions) -> None:
        """`rows`: (label, note, icon) each."""
        self.show([label for label, _note, _icon in rows], actions)
        self._notes = [note for _label, note, _icon in rows]
        self._icons = [icon for _label, _note, icon in rows]

    def note(self, node: int) -> str:
        return self._notes[node]

    def icon(self, node: int) -> str:
        return self._icons[node]


RUN_ITEM = "Run"


def target_menu(targets: Sequence[Target], row: int | None) -> list[str] | None:
    """The right-click menu of a target row: Run for an executable, none for the others."""
    if row is None or not 0 <= row < len(targets):
        return None
    return [RUN_ITEM] if targets[row].type == "executable" else None


def target_rows(model: BuildModel) -> list[tuple[str, str, str]]:
    """Each target's name, its type in muted text, and an icon that tells what can run."""
    return [(target.name, "" if f"({target.type})" in target.name else target.type, panel_icons.RUN if target.type == "executable" else LIBRARY) for target in model.targets]


def dependency_rows(found: Sequence[Dependency]) -> list[tuple[str, str, str]]:
    """Each name and version, and in muted text where it comes from: last, for a narrow panel cuts it."""
    return [
        (
            " ".join(part for part in (each.name, each.version) if part),
            " · ".join(part for part in ("" if each.downloaded else "not downloaded", each.source.removeprefix("https://")) if part),
            LIBRARY,
        )
        for each in found
    ]


def folder_summary(model: BuildModel | None) -> str:
    if model is None:
        return "No build folder yet"
    parts = [model.folder.name]
    for kind, files in (("native", model.native_files), ("cross", model.cross_files)):
        if files:
            parts.append(f"{kind}: " + ", ".join(pathlib.PurePath(path).name for path in files))
    return "  ·  ".join(parts)


def profile_said(name: str) -> str:
    """One of Cargo's, in a sentence."""
    return f"the {name} profile"


class Sections:
    """A PRISM TreeSource of titled `Rows`; one without rows does not show."""

    def __init__(self, *sections: tuple[str, Rows]) -> None:
        self._sections = sections  # a section's node is its index, whatever shows

    def _at(self, node: int) -> tuple[Rows, int]:
        row, section = divmod(node - len(self._sections), len(self._sections))
        return self._sections[section][1], row

    def _is_section(self, node: int) -> bool:
        return node < len(self._sections)

    def shown(self) -> list[int]:
        return [index for index, (_title, rows) in enumerate(self._sections) if rows.root_count()]

    def root_count(self) -> int:
        return len(self.shown())

    def root_at(self, index: int) -> int:
        return self.shown()[index]

    def child_count(self, node: int) -> int:
        return self._sections[node][1].root_count() if self._is_section(node) else 0

    def child_at(self, node: int, index: int) -> int:
        return len(self._sections) * (index + 1) + node

    def has_children(self, node: int) -> bool:
        return self._is_section(node)

    def label(self, node: int) -> str:
        if self._is_section(node):
            return self._sections[node][0]
        rows, row = self._at(node)
        return rows.label(row)

    def note(self, node: int) -> str:
        if self._is_section(node):
            return ""
        rows, row = self._at(node)
        return rows.note(row)

    def icon(self, node: int) -> str:
        if self._is_section(node):
            return ""
        rows, row = self._at(node)
        return rows.icon(row)

    def activate(self, node: int) -> None:
        if not self._is_section(node):
            rows, row = self._at(node)
            rows.activate(row)
