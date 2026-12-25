"""The files a Fortran file is compiled with, where no build system says it: those of its folder that have the modules it uses."""

from __future__ import annotations

import re
from collections.abc import Mapping

_USES = re.compile(r"^\s*use\b\s*(?:,\s*\w+\s*)?(?:::)?\s*(?P<name>\w+)", re.IGNORECASE | re.MULTILINE)
_HAS = re.compile(r"^\s*module\s+(?!(?:procedure|subroutine|function|pure|elemental|recursive|impure)\b)(?P<name>\w+)\s*(?:!.*)?$", re.IGNORECASE | re.MULTILINE)
_PART_OF = re.compile(r"^\s*submodule\s*\(\s*(?P<name>\w+)", re.IGNORECASE | re.MULTILINE)
_PROGRAM = re.compile(r"^\s*program\s+\w+", re.IGNORECASE | re.MULTILINE)


def _names(pattern: re.Pattern[str], text: str) -> set[str]:
    return {match["name"].lower() for match in pattern.finditer(text)}


def compiled_with(path: str, sources: Mapping[str, str]) -> list[str]:
    """`path` and those it needs, each behind what it uses itself. `sources`: the texts of its folder, itself among them."""
    others = {name: text for name, text in sources.items() if name != path and not _PROGRAM.search(text)}
    files = {module: name for name, text in others.items() for module in _names(_HAS, text)}
    parts = {module: [name for name, text in others.items() if module in _names(_PART_OF, text)] for module in files}
    ordered: list[str] = []
    waiting, met = [(path, False)], set()
    while waiting:
        name, ready = waiting.pop()
        if ready:
            ordered.append(name)
        elif name not in met:
            met.add(name)
            text = sources[name]
            needed = sorted(files[module] for module in (_names(_USES, text) | _names(_PART_OF, text)) & files.keys())
            waiting += [*((part, False) for module in sorted(_names(_HAS, text)) for part in parts.get(module, ())), (name, True), *((file, False) for file in needed)]
    return ordered
