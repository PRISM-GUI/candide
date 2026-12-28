"""The scripts that packages run when they are installed, as those that fetch or compile a program: pnpm runs none that the project does not
allow, installs the packages all the same, and says that it failed."""

from __future__ import annotations

import re
from collections.abc import Iterable

from candide.core.ansi import strip_ansi

_REFUSED = "ERR_PNPM_IGNORED_BUILDS"
_OTHER = re.compile(r"ERR_PNPM_(?!IGNORED_BUILDS)\w+")  # another one of its errors, which says more
_NAMED = re.compile(r"Ignored build scripts: (.{1,4000}?)(?: help: |$)")
_FRAME = re.compile(r"[\s\u2502]+")  # its lines are cut to the width of a terminal, in a frame
_PACKAGE = re.compile(r"((?:@[a-z0-9_~-][\w.~-]*/)?[a-z0-9_~][\w.~-]*)@[\w.+-]+", re.IGNORECASE)


def held_back(lines: Iterable[str]) -> tuple[str, ...]:
    """The packages whose scripts did not run, when that is all that went wrong."""
    plain = [strip_ansi(line) for line in lines]
    if any(_OTHER.search(line) for line in plain):
        return ()
    start = next((at for at, line in enumerate(plain) if _REFUSED in line), None)
    if start is None:
        return ()
    said = _NAMED.search(_FRAME.sub(" ", " ".join(plain[start:])))
    names = [_PACKAGE.fullmatch(each.strip()) for each in said[1].split(",")] if said else []
    return tuple(dict.fromkeys(name[1] for name in names if name))
