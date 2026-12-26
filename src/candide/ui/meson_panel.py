"""The Meson panel's data: the active build folder's options as an editable table, and its
targets as rows that build when activated. Plain PRISM sources, no window."""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Collection, Sequence

from prism import icons

from candide.plugins.build_model import BuildModel, Library, Option, option_text
from candide.plugins.cmake_dependencies import Dependency

LIBRARY = icons.library
_COLUMNS = ("Option", "Value")  # a side panel has no room for more
_VALUE = _COLUMNS.index("Value")
# The project's own options first, then the ones people change most.
_SECTIONS = ("user", "core", "base", "compiler", "backend", "test", "directory")
_BOOLEANS = ("true", "false")
_TO_APPLY, _SET_HERE = "#F0A03060", "#5090F028"


_KINDS = ("buildtype", "configuration", "CMAKE_BUILD_TYPE")
_FOUND_BY = {"pkgconfig": "pkg-config", "internal": "of the project", "cmake": "", "system": "of the system", "library": "of the system", "builtin": "of the system", "not-found": "not found"}


def _section_rank(option: Option, own: Collection[str]) -> tuple[bool, int, str, str]:
    """The options of the libraries inside the project go last. Meson files them under "user" too ("fmt:tests"), CMake does not tell
    them apart: `own`, when it is known, has the project's."""
    rank = _SECTIONS.index(option.section) if option.section in _SECTIONS else len(_SECTIONS)
    others = ":" in option.name or bool(own) and option.section == "user" and option.name not in own
    return others, rank, option.section, option.name.lower()


def _accepts(option: Option, text: str) -> bool:
    if option.type == "boolean":
        return text in _BOOLEANS
    return not option.choices or text in option.choices


class OptionsTable:
    """A PRISM TableSource; an accepted edit waits in `pending` until it is applied, for each time it is the build system runs."""

    def __init__(self, changed: Callable[[], None] = lambda: None):
        self.changed = changed  # `pending` did
        self.pending: dict[str, str] = {}
        self._options: list[Option] = []
        self._defaults: dict[str, str] = {}
        self._own: set[str] = set()

    def show(self, options: Sequence[Option]) -> None:
        self._options = sorted(options, key=lambda option: _section_rank(option, self._own))
        now = {option.name: option_text(option) for option in options}
        self.pending = {name: value for name, value in self.pending.items() if now.get(name, value) != value}

    def know_defaults(self, offered: Sequence[Option]) -> None:
        """The options as the project gives them. One made of CMake's variables is not known before CMake runs."""
        self._defaults = {option.name: text for option in offered if "$" not in (text := option_text(option))}
        self._own = {option.name for option in offered if option.section == "user"}
        self.show(self._options)

    def forget(self) -> None:
        """What was not applied."""
        self.pending = {}

    @property
    def set_here(self) -> list[str]:
        """Those that are not worth what the project gives them."""
        return [option.name for option in self._options if self._differs(option)]

    def _differs(self, option: Option) -> bool:
        return self._defaults.get(option.name, option_text(option)) != option_text(option)

    def _value(self, option: Option) -> str:
        return self.pending.get(option.name, option_text(option))

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._options)

    def header(self, col: int) -> str:
        return _COLUMNS[col]

    def cell_text(self, row: int, col: int) -> str:
        option = self._options[row]
        return (option.name, self._value(option))[col]

    def about(self, row: int) -> str:
        """What the option is for, as the project says it, and what it would be worth of itself."""
        option = self._options[row] if row < len(self._options) else None
        if option is None:
            return ""
        said = f"{option.name}: {option.description}" if option.description else ""
        if not self._differs(option):
            return said
        return ". ".join([(said or option.name).rstrip("."), f"The project\u2019s default is {self._defaults[option.name] or 'empty'}"])

    def cell_tooltip(self, row: int, col: int) -> str | None:
        return self.about(row) or None

    def cell_fill(self, row: int, col: int) -> str | None:
        """The ones to apply stand out, and less the ones that somebody set."""
        option = self._options[row]
        if col != _VALUE:
            return None
        return _TO_APPLY if option.name in self.pending else _SET_HERE if self._differs(option) else None

    def editable(self, col: int) -> bool:
        return col == _VALUE

    def cell_check(self, row: int, col: int) -> bool | None:
        option = self._options[row]
        return self._value(option) == "true" if col == _VALUE and option.type == "boolean" else None

    def cell_choices(self, row: int, col: int) -> list[str] | None:
        option = self._options[row]
        return list(option.choices) if col == _VALUE and option.type in ("combo", "feature") and option.choices else None

    def set_cell(self, row: int, col: int, text: str) -> bool:
        option = self._options[row]
        if col != _VALUE or not _accepts(option, text):
            return False
        if text == option_text(option):
            self.pending.pop(option.name, None)
        else:
            self.pending[option.name] = text
        self.changed()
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


def library_rows(found: Sequence[Library]) -> list[tuple[str, str, str]]:
    return [(" ".join(part for part in (each.name, each.version) if part), _FOUND_BY.get(each.found_by, each.found_by), LIBRARY) for each in found]


def folder_summary(model: BuildModel | None) -> str:
    """How it is set up; its name is above."""
    if model is None:
        return "No build folder yet"
    kinds = [option_text(option) for option in model.options if option.name in _KINDS]
    parts = [*filter(None, kinds[:1]), *dict.fromkeys(f"{each.name} {each.version}".strip() for each in model.compilers)]
    for kind, files in (("native", model.native_files), ("cross", model.cross_files)):
        if files:
            parts.append(f"{kind}: " + ", ".join(pathlib.PurePath(path).name for path in files))
    return "  ·  ".join(parts)


def profile_said(name: str) -> str:
    """One of Cargo's, in a sentence."""
    return f"the {name} profile"
