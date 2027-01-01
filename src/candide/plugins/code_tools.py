"""The code.* commands: what a language server knows, asked by an agent the way it sees code: a file,
a 1-based line and a name, never a character offset. Files that are not open are opened for the time
of the question."""

from __future__ import annotations

import concurrent.futures
import functools
import pathlib
import re

from candide.core import notebook
from candide.core.code_model import FileChange, RenameError, Unavailable
from candide.core.core import Core
from candide.core.edits import apply_edits
from candide.core.files import save_text
from candide.core.location import Location, Position, Range
from candide.core.notebook_code import code_of, notebook_of

WAIT_SECONDS = 20.0
_MOST_LINES = 200
_WIDTH = 200


class CodeTools:
    """`files` opens documents and waits for their language server: the symbol graph's plugin."""

    def __init__(self, core: Core, files):
        self._core = core
        self._files = files
        self._root = core.workspace.root.resolve()
        for name, function, mutating in (
            ("code.symbols", self.symbols, False),
            ("code.outline", self.outline, False),
            ("code.definition", self.definition, False),
            ("code.implementations", self.implementations, False),
            ("code.references", self.references, False),
            ("code.describe", self.describe, False),
            ("code.rename", self.rename, True),
        ):
            core.commands.command(name, mutating=mutating)(_said(function))

    def symbols(self, query: str, limit: int = 50) -> str:
        """Finds functions, classes and variables of the project by name (part of it is enough).
        One line each: `path:line kind name (in container)`."""
        if not self._core.code_model.providers():
            raise Unavailable("no language server runs: open a file, or ask code.outline of one first")
        woken = self._core.code_model.wake(WAIT_SECONDS)
        found = _answer(self._core.code_model.workspace_symbols_async(query))
        inside = [symbol for symbol in found if self._in_project(symbol.location.path)]
        if not inside and (refusals := self._core.code_model.refusals()):
            raise Unavailable("; ".join(refusals))
        listed = _listed([_symbol_line(symbol, symbol.location.path) for symbol in inside], limit, "No symbol")
        return listed + ("\n(the language server was just started: ask again if something is missing)" if woken else "")

    def outline(self, path: str) -> str:
        """The functions, classes and variables a file defines, in order, with their 1-based lines:
        what to read first in a long file."""
        with self._files.opened(path, WAIT_SECONDS):
            found = _answer(self._core.code_model.document_symbols_async(self._files.key(path)))
        return _listed([_symbol_line(symbol) for symbol in found], 1000, "No symbol")

    def definition(self, path: str, line: int, symbol: str) -> str:
        """Where `symbol`, used at the 1-based `line` of `path`, is defined: `path:line: code`."""
        with self._files.opened(path, WAIT_SECONDS):
            found = _answer(self._core.code_model.definition_async(self._at(path, line, symbol)))
        return self._places(found, _MOST_LINES, self._why_none(path) or "No definition")

    def implementations(self, path: str, line: int, symbol: str) -> str:
        """What overrides the method or derives from the class `symbol` of the 1-based `line` of `path`, one `path:line: code` a line."""
        with self._files.opened(path, WAIT_SECONDS):
            found = _answer(self._core.code_model.kin_async(self._at(path, line, symbol), "implementation"))
        if found is None:
            raise Unavailable("this language's server does not know implementations: search the text instead")
        return self._places(found, _MOST_LINES, "No implementation")

    def references(self, path: str, line: int, symbol: str, limit: int = _MOST_LINES) -> str:
        """Every use of `symbol` (named at the 1-based `line` of `path`) in the project, found by the
        language server: no comment, string or namesake, unlike a text search."""
        with self._files.opened(path, WAIT_SECONDS):
            found = _answer(self._core.code_model.references_async(self._at(path, line, symbol)))
        more = "\n(the language server still reads the project: ask again for the rest)" if self._files.indexing(path) else ""
        return self._places(found, limit, self._why_none(path) or "No reference") + more

    def describe(self, path: str, line: int, symbol: str) -> str:
        """The type, signature and documentation of `symbol`, named at the 1-based `line` of `path`."""
        with self._files.opened(path, WAIT_SECONDS):
            said = _answer(self._core.code_model.hover_async(self._at(path, line, symbol)))
        return said or self._why_none(path) or "Nothing is known of it"

    def rename(self, path: str, line: int, symbol: str, new_name: str) -> str:
        """Renames `symbol` (named at the 1-based `line` of `path`) everywhere in the project, and
        writes the files. Refused when one of them has edits the user did not save."""
        with self._files.opened(path, WAIT_SECONDS):
            edits = _answer(self._core.code_model.rename_async(self._at(path, line, symbol), new_name))
        if files := [edit.path for edit in edits if isinstance(edit, FileChange)]:
            return f"refused: it also renames {', '.join(files)}, which the user does with Rename Symbol"
        by_path: dict[str, list] = {}
        if unsaved := self._unsaved_notebooks(edits):
            return f"refused: unsaved edits in {', '.join(unsaved)}"
        for edit in _in_files(edits):
            if self._in_project(edit.path):
                by_path.setdefault(self._files.key(edit.path), []).append(edit)
        texts = {name: self._text(name) for name in by_path}
        if unsaved := [name for name, text in texts.items() if text != self._on_disk(name)]:
            return f"refused: unsaved edits in {', '.join(unsaved)}"
        made = {name: apply_edits(texts[name], some) for name, some in by_path.items()}
        unwritten: list[str] = []
        for name, text in made.items():
            try:
                save_text(self._root / name, text)
            except OSError:
                unwritten.append(name)
        written = [name for name in by_path if name not in unwritten]
        said = f"Renamed {sum(len(by_path[name]) for name in written)} places in {', '.join(written) or 'no file'}"
        return said + (f"; not written: {', '.join(unwritten)}" if unwritten else "")

    def _why_none(self, path: str) -> str:
        """What its language server said when it could not read the file at all."""
        facts = self._core.facts.of(self._files.key(path), "diagnostic")
        return next((fact.message for fact in facts if (fact.data or {}).get("code") == "unread"), "")

    def _unsaved_notebooks(self, edits: list) -> list[str]:
        """The open ones whose cells are not as in the file: only the file is written, and the window reads it again."""
        names = {edit.path: path for edit in edits if (path := notebook_of(edit.path)) is not None}
        saved = lambda path: code_of(notebook.read((self._root / path).read_bytes()).cells).text
        return [path for name, path in names.items() if self._text(name) != saved(path)]

    def _in_project(self, path: str) -> bool:
        return not pathlib.PurePath(self._files.key(path)).is_absolute()

    def _on_disk(self, path: str) -> str:
        return (self._root / path).read_text(encoding="utf-8")

    def _text(self, path: str) -> str:
        document = self._core.documents.get(path)
        return self._on_disk(path) if document is None else document.text

    def _at(self, path: str, line: int, symbol: str) -> Location:
        """The use of `symbol` nearest to `line`: agents count lines a little wrong."""
        key = self._files.key(path)
        word = re.compile(rf"(?<!\w){re.escape(symbol.split('.')[-1].split('::')[-1])}(?!\w)")
        lines = self._text(key).splitlines()
        uses = [(abs(number + 1 - line), number, match.start()) for number, text in enumerate(lines) if (match := word.search(text))]
        if not uses:
            raise Unavailable(f"{symbol} is not in {path}")
        _far, number, column = min(uses)
        at = Position(number, len(lines[number][:column].encode("utf-16-le")) // 2)
        return Location(key, Range(at, at))

    def _places(self, found: list[Location], limit: int, nothing: str) -> str:
        found = _in_files(found)
        texts: dict[str, list[str]] = {}

        def line_of(place: Location) -> str:
            if place.path not in texts:
                try:
                    texts[place.path] = self._text(place.path).splitlines()
                except (OSError, UnicodeDecodeError):
                    texts[place.path] = []
            lines, number = texts[place.path], place.range.start.line
            code = lines[number].strip()[:_WIDTH] if number < len(lines) else ""
            return f"{place.path}:{number + 1}: {code}"

        # The code of a file outside the project stays unread: only its place is said.
        said = [
            line_of(place) if self._in_project(place.path) else f"{place.path}:{place.range.start.line + 1}"
            for place in found
        ]
        return _listed(said, limit, nothing)


def _in_files(found: list) -> list:
    """Places or edits, without those in the code of a notebook's cells: the server says them in its file too."""
    return [each for each in found if notebook_of(each.path) is None]


def _answer(future: concurrent.futures.Future):
    return future.result(WAIT_SECONDS)


def _symbol_line(symbol, path: str = "") -> str:
    place = f"{path}:" if path else ""
    inside = f" (in {symbol.container})" if symbol.container else ""
    return f"{place}{symbol.location.range.start.line + 1} {symbol.kind} {symbol.name}{inside}"


def _listed(lines: list[str], limit: int, nothing: str) -> str:
    limit = max(1, limit)
    more = [f"... and {len(lines) - limit} more"] if len(lines) > limit else []
    return "\n".join([*lines[:limit], *more]) or nothing


def _said(function):
    """`function`, whose problems the agent reads as an answer."""
    @functools.wraps(function)
    def run(*args, **keywords):
        try:
            return function(*args, **keywords)
        except (TimeoutError, concurrent.futures.TimeoutError):
            return f"unavailable: the language server did not answer in {WAIT_SECONDS:g} s"
        except (Unavailable, RenameError, OSError, UnicodeDecodeError) as error:
            return f"unavailable: {error}"

    return run
