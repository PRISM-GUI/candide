"""Old C that a newer compiler refuses by default: what C23 changed (GCC 15 takes it when no standard is named), and mistakes that were only
warnings before GCC 14 and clang 16."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import NamedTuple

STANDARD = "gnu17"
_ALLOWED = tuple(f"-Wno-error={name}" for name in ("implicit-function-declaration", "implicit-int", "int-conversion", "incompatible-pointer-types", "return-mismatch"))
_SAID = r"^(?P<file>.+\.[ch]):\d+:\d+: error: "
_KEYWORD = r"['\u2018](?:bool|true|false|nullptr|thread_local|static_assert|alignas|alignof)['\u2019]"
_BEFORE_C23 = re.compile(
    _SAID + r"(?:too many arguments to function ['\u2018]\w+['\u2019]; expected 0, have \d"
    r"|number of arguments doesn['\u2019]t match prototype"
    rf"|{_KEYWORD} cannot be (?:defined via|used here)|cannot use keyword {_KEYWORD} as|expected identifier or .{{1,9}} before {_KEYWORD})"
)
_ONCE_A_WARNING = re.compile(_SAID + r".*\[-W(?:implicit-function-declaration|implicit-int|int-conversion|incompatible-pointer-types|return-mismatch)\]$")
_NAMES_ONE = re.compile(r"(?:^|\s)-std=\S")
_LEAST, _LEAST_FILES = 5, 2  # one in new code is a mistake of its author's
_LONGEST = 2000  # letters of a line


class OldC(NamedTuple):
    before_c23: bool
    allowed: tuple[str, ...]  # options of the compiler

    @property
    def text(self) -> str:
        if not self.before_c23:
            return "Errors that were only warnings before GCC 14 and clang 16"
        also = ", and has errors that were only warnings before GCC 14" if self.allowed else ""
        return f"This C is older than C23, which GCC takes since version 15 when no standard is named{also}"

    @property
    def flags(self) -> str:
        """What a Makefile is to give the compiler."""
        return " ".join([*([f"-std={STANDARD}"] if self.before_c23 else []), *self.allowed])

    @property
    def words(self) -> str:
        return "Build as C17" if self.before_c23 else "Allow Them"


def old_c(lines: Iterable[str]) -> OldC | None:
    """What a build's output tells, without its colours."""
    names_one, before, warned = False, False, []
    for line in lines:
        names_one = names_one or _NAMES_ONE.search(line) is not None
        if len(line) <= _LONGEST and " error: " in line:
            before = before or _BEFORE_C23.match(line) is not None
            warned += [found["file"]] if (found := _ONCE_A_WARNING.match(line)) else []
    enough = len(warned) >= _LEAST and len(set(warned)) >= _LEAST_FILES
    found = OldC(before and not names_one, _ALLOWED if enough else ())
    return found if any(found) else None


def options(found: OldC, system: str, now: Sequence[str]) -> dict[str, str]:
    """Of the build folder, `now`: the words the C compiler is given already."""
    names = {"meson": ("c_std", STANDARD, "c_args"), "cmake": ("CMAKE_C_STANDARD", STANDARD.removeprefix("gnu"), "CMAKE_C_FLAGS")}
    standard, value, flags = names[system]
    every = [*now, *(each for each in found.allowed if each not in now)]
    given = {flags: repr(every) if system == "meson" else " ".join(every)} if found.allowed else {}
    return {**({standard: value} if found.before_c23 else {}), **given}
