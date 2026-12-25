"""The imports of JavaScript and TypeScript files that name a file by its path, once it has another."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Collection, Container, Iterable, Iterator

from candide.core.js_aliases import JsAliases
from candide.core.js_files import LEFT_OUT, file_of, said_alike

JS_SUFFIXES = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"})
READERS = JS_SUFFIXES | {".vue", ".svelte"}
_IMPORT = re.compile(r"""\b(?:from|import|require)\b\s*+\(?\s*+(?P<quote>['"])(?P<name>[^'"\n]++)(?P=quote)""")
_LONGEST_FIRST = sorted(LEFT_OUT, key=len, reverse=True)
_MAY_BE_ALIASES = ("@", "~")  # of a bundler's own settings, which are not read

Move = Callable[[str], str | None]


def imports_changed(
    path: str, text: str, files: Collection[str], going: Container[str], move: Move, aliases: JsAliases
) -> Iterator[tuple[int, int, str | None]]:
    """The place in `text` of each import that changes and what it becomes, None when only the user can tell: `@/a`
    may go by the settings of a bundler. `going`: the `alias_ends` of the files that `move` gives another name."""
    folder, new_folder = (posixpath.dirname(each) for each in (path, move(path) or path))
    for match in _IMPORT.finditer(text):
        name = match["name"]
        if name.partition("/")[0] not in (".", ".."):
            is_known, now = aliases.follow(path, name)
            first, _slash, rest = name.partition("/")
            if now is not None or not is_known and (first in _MAY_BE_ALIASES or first.startswith("#")) and rest in going:
                yield *match.span("name"), now
            continue
        found = file_of(posixpath.normpath(posixpath.join(folder, name)), files)
        if found is None:
            continue
        now = said_alike(name, found, posixpath.relpath(move(found) or found, new_folder or "."))
        if posixpath.normpath(now) != posixpath.normpath(name):
            yield *match.span("name"), now


def alias_ends(paths: Iterable[str]) -> set[str]:
    """What an import by an alias (`@/lib/a`) may end with to name one of `paths`."""
    ends = set()
    for path in paths:
        whole = path.removesuffix(next((suffix for suffix in _LONGEST_FIRST if path.endswith(suffix)), ""))
        for said in (path, whole, whole.removesuffix("/index")):
            parts = said.split("/")
            ends.update("/".join(parts[at:]) for at in range(len(parts)))
    return ends
