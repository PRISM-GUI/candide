"""The presets of CMakePresets.json, CMakeUserPresets.json and the files these include
(https://cmake.org/cmake/help/latest/manual/cmake-presets.7.html). Pure."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass

from candide.core.files import read_json

_FILES = ("CMakePresets.json", "CMakeUserPresets.json")
_KEYS = {"configurePresets": "configure", "buildPresets": "build", "testPresets": "test", "packagePresets": "package", "workflowPresets": "workflow"}
KINDS = tuple(_KEYS.values())
_MAX_BYTES = 1_000_000
_MOST_FILES = 50


@dataclass(frozen=True)
class Preset:
    kind: str  # one of KINDS
    name: str
    configure: str  # the configure preset that says its folder: its own name for one of these
    asks: tuple[str, ...] = ()  # of a build: its targets, its words for the build program, and what it inherits from that is not there
    steps: tuple[tuple[str, str], ...] = ()  # of a workflow: kinds and names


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
            steps = tuple((str(step.get("type")), str(step.get("name"))) for step in _dicts(preset.get("steps")))
            configure = name if kind == "configure" else _first(steps) if kind == "workflow" else _inherited(presets, name, "configurePreset")
            if not preset.get("hidden") and configure in said["configure"]:
                found.append(Preset(kind, name, configure, _asked(presets, name) if kind == "build" else (), steps))
    return found


def _first(steps: tuple[tuple[str, str], ...]) -> str | None:
    """A workflow starts with a configure preset, that of all its steps."""
    return steps[0][1] if steps and steps[0][0] == "configure" else None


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
    said = (presets.get(each, {}).get(key) for each in _line_of(presets, name))
    return next((value for value in said if isinstance(value, str)), None)


def _asked(presets: dict[str, dict], name: str) -> tuple[str, ...]:
    """Of all it inherits from, also what CMake would leave out: more than it does, never less."""
    line = _line_of(presets, name)
    said = [word for each in line for key in ("targets", "nativeToolOptions") for word in _words(presets.get(each, {}).get(key))]
    return (*said, *(each for each in line if each not in presets))


def _line_of(presets: dict[str, dict], name: str) -> list[str]:
    """The preset, then all it inherits from, the nearest first; also those that are not there."""
    waiting, line = [name], []
    while waiting:
        now = waiting.pop(0)
        if now not in line:
            line.append(now)
            waiting[:0] = _words(presets.get(now, {}).get("inherits"))
    return line


def _words(said: object) -> list[str]:
    return [said] if isinstance(said, str) else [str(each) for each in said] if isinstance(said, list) else []
