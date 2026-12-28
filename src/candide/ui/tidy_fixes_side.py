"""The changes clang-tidy itself proposes: one at the caret or on a row of Problems, or all of a kind in the project.
Held by the window, `w`. UI thread."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable

from candide.core import tidy_fixes
from candide.core.code_model import TextEdit
from candide.core.edits import changed_span
from candide.core.facts import Fact
from candide.core.location import Position, Range, byte_to_utf16
from candide.plugins.build_plugin import CHECK_SOURCE
from candide.plugins.clang_tidy_check import text_now, told, with_a_fix

MOST_LETTERS = 80
_BRACKET = re.compile(r"\s\[[^\]]*\]$")


class TidyFixesSide:
    def __init__(self, window):
        self.w = window
        self._shown: list[tuple[str, Callable[[], None]]] = []  # what the menu of Problems offers

    def fixes(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        """For the list of Quick Fix: those of the problems clang-tidy found on the caret's line."""
        document = self.w._documents.get(path)
        if document is None or path in self.w._library:
            return []
        return [offer for fact, fix in self._here(path, document.caret[0]) for offer in self._offers((fact, fix))]

    def offered(self, fact: Fact | None) -> list[str]:
        """The rows a menu of Problems shows for `fact`, kept for the one that is chosen."""
        fix = self._fix_of(fact) if fact is not None else None
        self._shown = self._offers((fact, fix)) if fix is not None else []
        return [label for label, _act in self._shown]

    def chosen(self, label: str) -> bool:
        """Whether `label` is one of them, which it then makes."""
        act = dict(self._shown).get(label)
        if act is None:
            return False
        act()
        return True

    def _here(self, path: str, line: int) -> list[tuple[Fact, tidy_fixes.Fix]]:
        return [(fact, fix) for fact, fix in with_a_fix(self.w.core) if fact.location.path == path and fact.location.range.start.line == line]

    def _fix_of(self, fact: Fact) -> tidy_fixes.Fix | None:
        return tidy_fixes.fix_of((fact.data or {}).get("fix")) if fact.source == CHECK_SOURCE else None

    def _offers(self, pair: tuple[Fact, tidy_fixes.Fix]) -> list[tuple[str, Callable[[], None]]]:
        """The one, and all of its kind when the project has more than one problem of that check."""
        fact, fix = pair
        if fact.location.path in self.w._library:
            return []
        everywhere = [(other, theirs) for other, theirs in with_a_fix(self.w.core) if theirs.check == fix.check]
        rows = [(_label(fact), functools.partial(self._make, [pair]))]
        return [*rows, (f"Fix all {len(everywhere)} of {fix.check}", functools.partial(self._make, everywhere))] if len(everywhere) > 1 else rows

    def _make(self, pairs: list[tuple[Fact, tidy_fixes.Fix]]) -> None:
        """Their changes on the texts as they are now, a file's at once; then the problems they came from go."""
        core = self.w.core
        fixed = tidy_fixes.made([fix for _fact, fix in pairs], functools.partial(text_now, core))
        unwritten = self.w._changing.apply_everywhere([_whole(path, text_now(core, path), text) for path, text in fixed.texts.items()])
        self.w.status.value = told(core, pairs, fixed, unwritten)


def _whole(path: str, old: str, new: str) -> TextEdit:
    """The one place the file changed, in the editor's line and UTF-16 character: a single undo step."""
    start, end, said = changed_span(old, new)
    return TextEdit(path, Range(_position(old, start), _position(old, end)), said)


def _position(text: str, place: tuple[int, int]) -> Position:
    line, byte = place
    return Position(line, byte_to_utf16(text.split("\n")[line], byte))


def _label(fact: Fact) -> str:
    said = " ".join(_BRACKET.sub("", fact.message).split())
    return f"Fix: {said if len(said) <= MOST_LETTERS else said[:MOST_LETTERS - 1] + '…'}"
