"""Which file the path of a JavaScript or TypeScript import names, and how the same words name another one."""

from __future__ import annotations

import posixpath
from collections.abc import Collection

LEFT_OUT = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")  # as they are looked for
_COMPILED = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}  # TypeScript names what it will be


def file_of(path: str, files: Collection[str]) -> str | None:
    stem, suffix = posixpath.splitext(path)
    names = [path, *(stem + other for other in _COMPILED.get(suffix, ())), *(path + other for other in LEFT_OUT)]
    return next((name for name in [*names, *(f"{path}/index{other}" for other in LEFT_OUT)] if name in files), None)


def said_alike(name: str, found: str, now: str) -> str:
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
