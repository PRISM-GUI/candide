"""Programs that are watched as they run, for wrong uses of memory and data races: built with a compiler's sanitizers, or run under valgrind."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping

SANITIZERS = {"memory": "address,undefined", "threads": "thread"}
FAILED = 99  # valgrind's exit code when it found something
_FRAMES = "-fno-omit-frame-pointer"


def sanitizer(kind: str, platform: str = sys.platform) -> str:
    if kind not in SANITIZERS:
        raise ValueError(f"no such check: {kind!r}. There are {', '.join(SANITIZERS)}")
    if platform == "win32":
        if kind != "memory":
            raise ValueError("Windows' compilers have no check for data races")
        return "address"  # the only one that MSVC has
    return SANITIZERS[kind]


def folder_of(kind: str) -> str:
    """The build folder its tests are built in."""
    return f"build-{kind}"


def is_watched_folder(name: str) -> bool:
    return name in map(folder_of, SANITIZERS)


def meson_options(kind: str) -> list[str]:
    """b_lundef: clang's sanitizers are only in the program, not in its libraries. optimization: without any, watched programs crawl."""
    return [f"b_sanitize={sanitizer(kind)}", "b_lundef=false", "optimization=1"]


def compiler_flags(kind: str, platform: str = sys.platform) -> str:
    checks = sanitizer(kind, platform)
    return f"/fsanitize={checks}" if platform == "win32" else f"-O1 -fsanitize={checks} {_FRAMES}"


def valgrind(program: str) -> list[str]:
    return [program, "--fullpath-after=", "--leak-check=full", "--track-origins=yes", f"--error-exitcode={FAILED}"]


class MemoryChecks:
    """What the watched programs are told, but for what the user's own environment says."""

    def __init__(self) -> None:
        self.leaks_refused = False  # a container may forbid what looking for leaks needs, and then every program fails

    def environment(self, stops: bool = False, environ: Mapping[str, str] = os.environ) -> dict[str, str]:
        """`stops`: at the first undefined behaviour; else the program goes on, and a test would pass."""
        said = {
            "UBSAN_OPTIONS": "print_stacktrace=1" + (":halt_on_error=1" if stops else ""),
            "TSAN_OPTIONS": "second_deadlock_stack=1",
            **({"ASAN_OPTIONS": "detect_leaks=0"} if self.leaks_refused else {}),
        }
        return {name: value for name, value in said.items() if name not in environ}
