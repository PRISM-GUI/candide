"""The name a Rust file or folder has in the code, and where the code still says it once it has another name."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable

from candide.core.edits import apply_edits

SUFFIX = ".rs"
_ROOTS = frozenset(("build", "lib", "main"))  # a crate's own, which no line names
_NAME = re.compile(r"(?:r#)?(?P<name>[^\W\d]\w*)")
_NO_CODE = re.compile(r"""r(#*)".*?"\1|//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*+"|'(?:\\[^\n]|[^\\'\n])'""", re.DOTALL)


def module_of(path: str) -> tuple[str, str]:
    """The folder it is looked for in and the name the code gives it, "" when it has none: `src/deep/mod.rs` is `deep` of `src`."""
    whole = path.rstrip("/").removesuffix(SUFFIX)
    folder, name = posixpath.split(whole)
    if name == "mod" and path.endswith(SUFFIX):
        folder, name = posixpath.split(folder)
    elif name in _ROOTS and path.endswith(SUFFIX):
        return folder, ""
    match = _NAME.fullmatch(name)
    return folder, match["name"] if match else ""


def still_named(files: Iterable[str], read: Callable[[str], str | None], edits: Iterable, old: str, new: str) -> list[str]:
    """The Rust files that name `old` once `edits` are made and it is `new`: a server leaves out what is in a macro of the standard
    library, and answers nothing of a file that goes to another folder."""
    folder, module = module_of(old)
    if not module or module_of(new) == (folder, module):
        return []
    changes: dict[str, list] = {}
    for edit in edits:
        changes.setdefault(edit.path, []).append(edit)
    crate = _crate_of(folder)
    word = rf"(?:r#)?{module}\b"
    above = "crate" if folder == crate else re.escape(posixpath.basename(folder))
    through = re.compile(rf"\b{above}\s*::\s*{word}")
    declared, used = re.compile(rf"\bmod\s+{word}\s*;"), re.compile(rf"(?<!\w){word}\s*::")
    left = []
    for path in sorted(files):
        if not path.endswith(SUFFIX) or crate and not path.startswith(f"{crate}/") or (text := read(path)) is None:
            continue
        code = _NO_CODE.sub(" ", apply_edits(text, changes.get(path, [])))
        may_declare = posixpath.dirname(path) == folder or path == f"{folder}{SUFFIX}"
        if through.search(code) or path in changes and used.search(code) or may_declare and declared.search(code):
            left.append(path)
    return left


def _crate_of(folder: str) -> str:
    """The folder of a crate's sources; "" when that cannot be told."""
    parts = folder.split("/")
    return "/".join(parts[: len(parts) - parts[::-1].index("src")]) if "src" in parts else ""
