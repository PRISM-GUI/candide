"""The imports of JavaScript and TypeScript files that name a file by its path, once it has another."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Collection, Container, Iterable, Iterator

JS_SUFFIXES = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"})
READERS = JS_SUFFIXES | {".vue", ".svelte"}
_IMPORT = re.compile(r"""\b(?:from|import|require)\b\s*+\(?\s*+(?P<quote>['"])(?P<name>(?:\.{1,2}|@|~)(?:/[^'"\n]*+)?)(?P=quote)""")
_LEFT_OUT = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")  # as they are looked for
_LONGEST_FIRST = sorted(_LEFT_OUT, key=len, reverse=True)
_COMPILED = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}  # TypeScript names what it will be

Move = Callable[[str], str | None]


def imports_changed(path: str, text: str, files: Collection[str], going: Container[str], move: Move) -> Iterator[tuple[int, int, str | None]]:
    """The place in `text` of each import that changes and what it becomes, None when only the user can tell: `@/a`
    goes by the settings of the project's tools. `going`: the `alias_ends` of the files that `move` gives another name."""
    folder, new_folder = (posixpath.dirname(each) for each in (path, move(path) or path))
    for match in _IMPORT.finditer(text):
        name = match["name"]
        if not name.startswith("."):
            if name.partition("/")[2] in going:
                yield *match.span("name"), None
            continue
        found = _file_of(posixpath.normpath(posixpath.join(folder, name)), files)
        if found is None:
            continue
        now = _said_alike(name, found, posixpath.relpath(move(found) or found, new_folder or "."))
        if posixpath.normpath(now) != posixpath.normpath(name):
            yield *match.span("name"), now


def _file_of(path: str, files: Collection[str]) -> str | None:
    stem, suffix = posixpath.splitext(path)
    names = [path, *(stem + other for other in _COMPILED.get(suffix, ())), *(path + other for other in _LEFT_OUT)]
    return next((name for name in [*names, *(f"{path}/index{other}" for other in _LEFT_OUT)] if name in files), None)


def _said_alike(name: str, found: str, now: str) -> str:
    """`now`, a path, written as `name` names `found`: without its suffix, without `index`, or with the compiled one's."""
    suffix = ".d.ts" if now.endswith(".d.ts") else posixpath.splitext(now)[1]
    last = posixpath.basename(name.rstrip("/"))
    if last == posixpath.basename(found):
        said = now
    elif posixpath.splitext(last)[1] in _COMPILED and posixpath.splitext(last)[0] == posixpath.splitext(posixpath.basename(found))[0]:
        compiled = next((js for js, sources in _COMPILED.items() if suffix in sources), suffix)
        said = now.removesuffix(suffix) + compiled
    else:
        said = now.removesuffix(suffix)
        if posixpath.splitext(posixpath.basename(found))[0].startswith("index") and last != "index":
            said = posixpath.dirname(said) or "." if posixpath.basename(said) == "index" else said
    return said if said.startswith(".") else f"./{said}"


def alias_ends(paths: Iterable[str]) -> set[str]:
    """What an import by an alias (`@/lib/a`) may end with to name one of `paths`."""
    ends = set()
    for path in paths:
        whole = path.removesuffix(next((suffix for suffix in _LONGEST_FIRST if path.endswith(suffix)), ""))
        for said in (path, whole, whole.removesuffix("/index")):
            parts = said.split("/")
            ends.update("/".join(parts[at:]) for at in range(len(parts)))
    return ends
