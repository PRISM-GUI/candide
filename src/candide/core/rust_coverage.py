"""What counts the lines that Rust tests run: cargo-llvm-cov, and the two tools of LLVM it asks: those of rustup's component,
else the system's, for a Rust that did not come from rustup."""

from __future__ import annotations

import os
import pathlib
import shutil
from collections.abc import Collection
from dataclasses import dataclass, field

from candide.core.programs import find

PROGRAM, TOOLS = "cargo-llvm-cov", "llvm-tools"
_TOOLS = {"LLVM_COV": "llvm-cov", "LLVM_PROFDATA": "llvm-profdata"}


@dataclass(frozen=True)
class Counter:
    program: str = ""
    env: dict[str, str] = field(default_factory=dict)
    lacks: str = ""  # PROGRAM or TOOLS


def counter(sysroot: str, outside: Collection[pathlib.Path] = ()) -> Counter:
    """`sysroot`: what `rustc --print sysroot` answers."""
    if (program := find(PROGRAM, outside=outside)) is None:
        return Counter(lacks=PROGRAM)
    if _TOOLS.keys() <= os.environ.keys() or any(pathlib.Path(sysroot).glob("lib/rustlib/*/bin/llvm-cov*")):
        return Counter(program)
    tools = {name: shutil.which(tool) for name, tool in _TOOLS.items()}
    if by_rustup(sysroot) or None in tools.values():
        return Counter(program, lacks=TOOLS)
    return Counter(program, tools)


def by_rustup(sysroot: str) -> bool:
    return pathlib.Path(sysroot).parent.name == "toolchains"
