"""Panels that only some languages have a use for: a sketch for an Arduino needs no Python console, a paper no debugger."""

from __future__ import annotations

from collections.abc import Collection

from candide.core.core import Core

_PYTHON = frozenset({"python"})
_CALLS = frozenset({"cpp", "go", "javascript", "python", "rust"})  # those whose servers know who calls what
_ALSO = {"ipynb": "python"}  # files that are no language of their own


class FittingPanels:
    """Held by the window. Nothing is taken away once it was shown."""

    def __init__(self, window):
        self.w = window
        for name in _without_use(window.core):
            if name in {panel for panel, _title, _build in window.core.panels.entries()}:
                window.core.panels.hold_back(name)

    def look(self) -> None:
        """Logic thread: the project's files changed."""
        needless = _without_use(self.w.core)
        for name in set(_wanted_by(self.w.core)) - needless:
            self.w.let_in_panel(name)


def _wanted_by(core: Core) -> dict[str, Collection[str]]:
    """Panel -> the languages it is for."""
    debugged = {language.name for language in core.languages.all() if language.debuggers}
    return {"console": _PYTHON, "debug": debugged, "debug_console": debugged, "symbol_graph": _CALLS}


def _without_use(core: Core) -> set[str]:
    there = _languages(core)
    return {panel for panel, languages in _wanted_by(core).items() if there.isdisjoint(languages)}


def _languages(core: Core) -> set[str]:
    suffixes = {path.rpartition(".")[2] for path in core.workspace.files()}
    known = {language.name for suffix in suffixes if (language := core.languages.for_path(f"a.{suffix}")) is not None}
    return known | {_ALSO[suffix] for suffix in suffixes & _ALSO.keys()}
