"""The project templates New Project offers: plain ones, those of PRISM apps, and the online ones the user
used before. The list and the trust live in the user's settings, never in a project."""

from __future__ import annotations

import dataclasses
import importlib.metadata
import json
import os
import pathlib

import prism

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_settings

_MAX_BYTES = 1_000_000
_MOST_RECENT = 10
_OWN = (  # in Candide's templates/ folder
    ("C++ or C project", "meson"), ("Python package", "python"), ("Rust crate", "rust"), ("Fortran project", "fortran"),
    ("TypeScript for Node", "node"), ("FPGA module", "fpga"), ("FPGA board", "fpga_board"),
    ("Microcontroller board", "mcu_board"),
)
_SHIPPED = (("PRISM C++ app", "cpp_app"), ("PRISM Python app", "python_app"))


@dataclasses.dataclass(frozen=True)
class Template:
    title: str
    source: str
    preset: dict[str, object]
    shipped: bool
    trusted: bool


def prism_version() -> str | None:
    """Which PRISM the projects made from a template use."""
    try:
        return importlib.metadata.version("prism-gui")
    except importlib.metadata.PackageNotFoundError:
        return None


def own_templates() -> list[Template]:
    folder = pathlib.Path(__file__).parent.parent / "templates"
    return [Template(title, str(folder / name), {}, True, True) for title, name in _OWN]


def shipped_templates() -> list[Template]:
    """Empty when this prism-gui is too old to ship templates, or its install lacks them."""
    project_template_dir = getattr(prism, "project_template_dir", None)
    if project_template_dir is None:
        return []
    try:
        source = str(project_template_dir())
    except OSError:
        return []
    return [Template(title, source, {"kind": kind}, True, True) for title, kind in _SHIPPED]


class TemplateStore:
    def __init__(self, path: pathlib.Path | None = None):
        self.path = path or user_settings() / "templates.json"

    def recent(self) -> list[Template]:
        trusted = self._strings("trusted")
        there = (source for source in self._strings("recent") if not _is_gone(source))
        return [Template(source, source, {}, False, source in trusted) for source in there]

    def remember(self, source: str) -> None:
        self._update(recent=[source, *(s for s in self._strings("recent") if s != source)][:_MOST_RECENT])

    def trust(self, source: str) -> None:
        self._update(trusted=[*(s for s in self._strings("trusted") if s != source), source])

    def is_trusted(self, source: str) -> bool:
        return source in self._strings("trusted")

    def last_parent(self) -> pathlib.Path | None:
        parent = self._data().get("last_parent")
        return pathlib.Path(parent) if isinstance(parent, str) else None

    def set_last_parent(self, path: pathlib.Path) -> None:
        self._update(last_parent=str(path))

    def _data(self) -> dict[str, object]:
        data = read_json(self.path, _MAX_BYTES)
        return data if isinstance(data, dict) else {}

    def _strings(self, key: str) -> list[str]:
        values = self._data().get(key)
        return [v for v in values if isinstance(v, str)] if isinstance(values, list) else []

    def _update(self, **changes: object) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, json.dumps({**self._data(), **changes}))


def _is_gone(source: str) -> bool:
    return os.path.isabs(source) and not os.path.exists(source)


def all_templates(store: TemplateStore) -> list[Template]:
    return [*own_templates(), *shipped_templates(), *store.recent()]
