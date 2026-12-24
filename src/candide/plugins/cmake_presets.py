"""The presets of CMakePresets.json, CMakeUserPresets.json and the files these include
(https://cmake.org/cmake/help/latest/manual/cmake-presets.7.html). Pure."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass

from candide.core.files import read_json

_FILES = ("CMakePresets.json", "CMakeUserPresets.json")
_KEYS = {"configurePresets": "configure", "buildPresets": "build", "testPresets": "test"}
_MAX_BYTES = 1_000_000
_MOST_FILES = 50


@dataclass(frozen=True)
class Preset:
    kind: str  # "configure", "build", "test"
    name: str
    configure: str  # the configure preset that says its folder: its own name for one of these


def read_presets(root: pathlib.Path) -> list[Preset]:
    """Hidden ones left out. One whose condition this computer does not meet is there: CMake says so when asked."""
    said: dict[str, dict[str, dict]] = {kind: {} for kind in _KEYS.values()}
    for entries in _files(root):
        for key, kind in _KEYS.items():
            for preset in _dicts(entries.get(key)):
                if "name" in preset:
                    said[kind].setdefault(str(preset["name"]), preset)
    found = []
    for kind, presets in said.items():
        for name, preset in presets.items():
            configure = name if kind == "configure" else _inherited(presets, name, "configurePreset")
            if not preset.get("hidden") and configure in said["configure"]:
                found.append(Preset(kind, name, configure))
    return found


def _files(root: pathlib.Path) -> list[dict]:
    waiting, seen, read = [root / name for name in _FILES], set(), []
    while waiting and len(seen) < _MOST_FILES:
        file = waiting.pop(0).resolve()
        if file in seen or not file.is_relative_to(root.resolve()):  # what is outside is not the project's word
            continue
        seen.add(file)
        said = read_json(file, _MAX_BYTES)
        if isinstance(said, dict):
            read.append(said)
            included = said.get("include")
            waiting += [file.parent / name for name in (included if isinstance(included, list) else []) if isinstance(name, str)]
    return read


def _dicts(entries: object) -> list[dict]:
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def _inherited(presets: dict[str, dict], name: str, key: str) -> str | None:
    """The preset's own `key`, else that of the first it inherits from that has one."""
    waiting, seen = [name], set()
    while waiting:
        now = waiting.pop(0)
        preset = presets.get(now)
        if preset is None or now in seen:
            continue
        seen.add(now)
        if isinstance(preset.get(key), str):
            return preset[key]
        above = preset.get("inherits", [])
        waiting[:0] = [str(each) for each in ([above] if isinstance(above, str) else above if isinstance(above, list) else [])]
    return None
