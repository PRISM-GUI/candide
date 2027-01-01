"""A file's own compile command, made into one that writes its assembly, and nothing anywhere else. Pure, but for the
response files it is given a way to read."""

from __future__ import annotations

import os
import pathlib
import re
import shlex
from collections.abc import Callable, Iterable, Iterator

ReadText = Callable[[str], str | None]

_LAUNCHERS = frozenset({"ccache", "sccache", "distcc", "icecc", "buildcache"})
_DEPTH = 5  # of a response file named in another

# What says which file is written, or what is made of the source; the next word is its value.
_TAKES_NEXT = frozenset({
    "-o", "--output", "-MF", "-MT", "-MQ", "-MJ", "-dumpdir", "-dumpbase", "-dumpbase-ext", "-aux-info",
    "-serialize-diagnostics", "--serialize-diagnostics", "-index-store-path", "-fdebug-compilation-dir",
    "-Xassembler", "-Xlinker",
})
# The same of clang's inner compiler: each word comes after its own -Xclang. A precompiled header made with other flags
# is refused by clang; the header itself is named beside it.
_INNER_TAKES_NEXT = frozenset({"-o", "-dependency-file", "-MT", "-serialize-diagnostic-file", "-include-pch", "-emit-pch"})
_DROPPED = re.compile(
    r"-[cSE]|--|-o.+|-M.*|-d[a-zA-Z].*|-save-temps.*|-g(?!cc).*|-aux-info=.*|-emit-.*|-Winvalid-pch|-W[al],.*"
    r"|--(output|dependencies|write-dependencies|write-user-dependencies|compile|assemble|preprocess|save-temps|dump|coverage|debug)(=.*)?"
    r"|-f(syntax-only|verbose-asm|stack-usage|test-coverage|profile-arcs|(no-)?fat-lto-objects|whole-program-vtables|split-lto-unit"
    r"|canon-prefix-map)"
    r"|-f(dump-|time-trace|callgraph-info|save-optimization-record|optimization-record-|opt-info|(no-)?diagnostics-|deps-|module-output"
    r"|profile-note=|lto|thinlto|embed-bitcode|crash-diagnostics|proc-stat-report"
    r"|(debug|file|macro|coverage|profile)-(prefix-map|compilation-dir)=).*"
)
# What a command may hold that nobody approved. A list of what is allowed, not of what is refused: compilers have many
# ways to run a program or to write a file (GCC's -fmodule-mapper=|program, clang's -mllvm -info-output-file=x).
_COMPILER = re.compile(r"(?:[\w.]+-)*(?:g\+\+|gcc|c\+\+|cc|clang(?:\+\+)?)(?:-[\d.]+)?(?:\.exe)?")
_PLAIN = re.compile(
    r"-[DUI].*|-(isystem|iquote|idirafter|include|imacros|isysroot|iframework|F).+|--sysroot=.*"
    r"|-O[\w]*|-std=[\w+:.-]+|-stdlib=[\w+]+|--target=[\w.-]+|-w|-W[\w+=-]*|-m(?!llvm)[\w.+=,-]+"
    r"|-f(?!plugin|pass-plugin|module)[\w+-]+(=[\w.+,-]*)?|-pipe|-pthread|-pedantic(-errors)?|-ansi|-nostdinc(\+\+)?|-ffreestanding"
)
_PLAIN_WITH_VALUE = frozenset({
    "-D", "-U", "-I", "-isystem", "-iquote", "-idirafter", "-include", "-imacros", "-isysroot", "--sysroot", "-iframework",
    "-F",
})
_WORD = re.compile(r"[\w.-]+")  # not a path: clang looks for programs named after its target
_PLAIN_WITH_WORD = {"-x": re.compile(r"c|c\+\+"), "-arch": _WORD, "-target": _WORD}  # clang gives other languages to a gcc it looks for
_LEVEL = re.compile(r"-O.*")
_EXECUTABLES = frozenset({".exe", ".com", ".bat", ".cmd"})  # what a program's file is called with on Windows
_VERSION = re.compile(r"(?<=[a-z])\d+p\d+")
_SAID = re.compile(r"-O.*|-std=.*|-m.*|--target=.*")


def words(command: str) -> list[str]:
    """The words of a command as a compile_commands.json writes it. ValueError when a quote is left open."""
    if os.name != "nt":
        return shlex.split(command)
    return [word.strip('"') for word in shlex.split(command, posix=False)]  # a path's \ is no escape there


def read_by_clang(flags: Iterable[str]) -> list[str]:
    """GCC takes the version of each extension of a RISC-V, as in -march=rv32i2p0_m; clang knows a few of them, refuses the
    others, and then reads nothing of the file."""
    return [_VERSION.sub("", flag) if flag.startswith("-march=rv") else flag for flag in flags]


def entry_words(entry: dict) -> list[str]:
    arguments = entry.get("arguments")
    return [str(word) for word in arguments] if isinstance(arguments, list) else words(str(entry.get("command") or ""))


def split_command(command: list[str]) -> tuple[str, list[str]]:
    """The compiler, without what launches it (ccache, a variable given to it), and its flags."""
    for at, word in enumerate(command):
        if pathlib.PurePath(word).stem.lower() not in _LAUNCHERS and "=" not in word:
            return word, command[at + 1 :]
    return "", []


def expanded(flags: Iterable[str], read: ReadText, depth: int = _DEPTH) -> Iterator[str]:
    """`flags` with what the response files (`@file`) say in their place: a flag in one would write files as well."""
    for flag in flags:
        if not flag.startswith("@"):
            yield flag
        elif depth and (text := read(flag[1:])) is not None:
            yield from expanded(words(text), read, depth - 1)


def without_outputs(flags: Iterable[str]) -> list[str]:
    """The flags that change the code made: not those that write a file, choose what is made, or hide where from."""
    kept, rest = [], list(flags)
    while rest:
        flag, value = rest[0], rest[1] if len(rest) > 1 else ""
        if flag in _TAKES_NEXT:
            taken, keep = 2, False
        elif flag == "-Xclang":
            taken, keep = (4, False) if value in _INNER_TAKES_NEXT else (2, True)
        elif flag == "-Xpreprocessor":  # a word that is no flag is the value of a -MF before it
            taken, keep = 2, value.startswith("-") and not value.startswith("-M")
        elif flag.startswith("-Wp,"):
            taken, keep = 1, not any(part.startswith("-M") for part in flag.split(","))
        else:
            taken, keep = 1, _DROPPED.fullmatch(flag) is None
        kept += rest[:taken] if keep else []
        rest = rest[taken:]
    return kept


def is_plain(compiler: str, flags: Iterable[str]) -> bool:
    """Whether this is a compiler, and its flags are known to run nothing else and to write no file."""
    rest = iter(flags)
    for flag in rest:
        if flag in _PLAIN_WITH_VALUE:
            if next(rest, None) is None:
                return False
        elif flag in _PLAIN_WITH_WORD:
            if _PLAIN_WITH_WORD[flag].fullmatch(next(rest, "")) is None:
                return False
        elif _PLAIN.fullmatch(flag) is None:
            return False
    return _COMPILER.fullmatch(pathlib.PurePath(compiler).name) is not None


def is_compiler(name: str) -> bool:
    """One of C or C++, by the name of its program."""
    return _COMPILER.fullmatch(name) is not None


def with_level(flags: list[str], level: str) -> list[str]:
    """`level`: -O2 and the like; empty for the project's own."""
    return [*(flag for flag in flags if _LEVEL.fullmatch(flag) is None), level] if level else flags


def is_optimized(flags: Iterable[str]) -> bool:
    levels = [flag for flag in flags if _LEVEL.fullmatch(flag)]
    return bool(levels) and levels[-1] not in ("-O0", "-Og")


def is_msvc(compiler: str) -> bool:
    return pathlib.PureWindowsPath(compiler).stem.lower() in ("cl", "clang-cl")


def said(compiler: str, flags: list[str]) -> str:
    """The compiler and what matters most of its flags, in a few words: of two levels, the one that counts."""
    levels = [flag for flag in flags if _LEVEL.fullmatch(flag)]
    level = levels[-1] if levels else "-O0"
    others = dict.fromkeys(flag for flag in flags if _SAID.fullmatch(flag) and flag not in levels)
    return " ".join([plain_name(compiler), "not optimised" if level == "-O0" else level, *others])


def plain_name(program: str) -> str:
    """A program as one writes it: `g++`, not the `g++.exe` its file is called on Windows."""
    path = pathlib.PurePath(program)
    return path.stem if path.suffix.lower() in _EXECUTABLES else path.name
