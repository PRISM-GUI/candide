"""What a project builds, for a side panel: its programs first, then its libraries, then the rest, and last what the projects
fetched into it build. Under each, its source files. A plain PRISM TreeSource, no window."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from typing import NamedTuple

from prism import icons

from candide.plugins.build_model import EMULATED, GOAL, PROGRAMS_AND_LIBRARIES, BuildModel, Target, shown_path
from candide.ui import panel_icons

BUILD, RUN, DEBUG, SHOW, LINKS, COPY = "Build", "Run", "Debug", "Go to Its Build File", "What It Uses and What Uses It\u2026", "Copy Its Name"
_ON_THE_ROW = {BUILD: icons.tools, RUN: panel_icons.RUN, DEBUG: panel_icons.DEBUG}  # also as buttons, on the row under the pointer


class _Node(NamedTuple):
    kind: str  # "target", "part" or "source"
    of: str  # which target, the name of the part
    path: str = ""


def _key(target: Target) -> str:
    return f"{target.name}\0{target.type}\0{target.id}"  # Cargo's have their package's id


def _rank(target: Target) -> tuple[int, str]:
    kind = 0 if target.runs else 1 if target.type in PROGRAMS_AND_LIBRARIES or "library" in target.type else 2
    return kind, target.name.lower()


def _icon(target: Target) -> str:
    if target.runs:
        return panel_icons.RUN
    return icons.library if "library" in target.type or target.type == "shared module" else icons.gear


class TargetsTree:
    """`choose(label, target)`: what a button or the right-click menu says; `open(path)`: a source file."""

    def __init__(self) -> None:
        self.choose: Callable[[str, Target], None] = lambda _label, _target: None
        self.open: Callable[[str], None] = lambda _path: None
        self._root = pathlib.Path()
        self._targets: dict[str, Target] = {}
        self._own: list[_Node] = []
        self._parts: dict[str, list[_Node]] = {}
        self._ids: dict[_Node, int] = {}  # kept: what is unfolded stays so when the build is read again
        self._keys: list[_Node] = []

    def show(self, model: BuildModel | None, root: pathlib.Path) -> None:
        self._root, targets = root, list(model.targets) if model else []
        if any(target.declared for target in targets):  # Meson's and CMake's; the others have few, in an order of their own
            targets.sort(key=_rank)
        self._targets = {_key(target): target for target in targets}
        self._own = [_Node("target", _key(target)) for target in targets if not target.part]
        self._parts = {}
        for target in targets:
            if target.part:
                self._parts.setdefault(target.part, []).append(_Node("target", _key(target)))

    def target(self, node: int | None) -> Target | None:
        key = self._keys[node] if node is not None and 0 <= node < len(self._keys) else None
        return self._targets.get(key.of) if key is not None and key.kind == "target" else None

    def menu(self, node: int | None) -> list[str] | None:
        target = self.target(node)
        if target is None:
            return None
        return [BUILD, *([RUN] if target.runs else []), *([DEBUG] if target.runs and target.type not in ("benchmark", EMULATED) else []), *([SHOW, LINKS] if target.declared else []), COPY]

    def activate(self, node: int) -> None:
        """A script runs, a program or a library is built, a source file opens."""
        key = self._keys[node]
        if target := self.target(node):
            self.choose(RUN if target.command else BUILD, target)
        elif key.kind == "source":
            self.open(key.path)

    def _tops(self) -> list[_Node]:
        return [*self._own, *(_Node("part", name) for name in sorted(self._parts, key=str.lower))]

    def _under(self, key: _Node) -> list[_Node]:
        if key.kind == "part":
            return self._parts.get(key.of, [])
        target = self._targets.get(key.of) if key.kind == "target" else None
        return [_Node("source", key.of, path) for path in target.sources] if target else []

    def _id(self, key: _Node) -> int:
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._own) + len(self._parts)

    def root_at(self, index: int) -> int:
        return self._id(self._tops()[index])

    def child_count(self, node: int) -> int:
        return len(self._under(self._keys[node]))

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._under(self._keys[node])[index])

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def label(self, node: int) -> str:
        key = self._keys[node]
        if key.kind == "source":
            return pathlib.PurePath(key.path).name
        target = self._targets.get(key.of) if key.kind == "target" else None
        return target.name if target else key.of

    def note(self, node: int) -> str:
        key = self._keys[node]
        if key.kind == "part":
            return "a library kept in the project"
        if key.kind == "source":
            folder = pathlib.PurePath(shown_path(pathlib.Path(key.path), self._root)).parent.as_posix()
            return "" if folder == "." else folder
        target = self._targets.get(key.of)
        return target.type if target and target.type != GOAL and f"({target.type})" not in target.name else ""

    def icon(self, node: int) -> str:
        key = self._keys[node]
        if key.kind != "target":
            return icons.repo if key.kind == "part" else icons.file_code
        return _icon(self._targets[key.of]) if key.of in self._targets else icons.gear

    def actions(self, node: int) -> list[str] | None:
        return [_ON_THE_ROW[label] for label in self._buttons(node)] or None

    def run_action(self, node: int, index: int) -> None:
        if target := self.target(node):
            self.choose(self._buttons(node)[index], target)

    def _buttons(self, node: int) -> list[str]:
        return [label for label in self.menu(node) or [] if label in _ON_THE_ROW]
