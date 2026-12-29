"""What `make -n -w` says it would run, read as shell: the files compiled with their commands, the programs and the libraries. Of a Makefile that shows
its commands as `CC x.o`, all of them. Pure."""

from __future__ import annotations

import os
import posixpath
import re
import shlex
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from candide.core.compile_flags import is_compiler

MOVES = re.compile(r"^\S*make\S*?(?:\[\d+\])?: (?P<how>Entering|Leaving) directory [`'\"](?P<folder>.+)['\"]$")
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".C", ".m", ".mm")
_OBJECTS = (".o", ".lo", ".obj", ".a", ".la", ".lib")
_AUTOMAKE = re.compile(r"`test -f '[^']*' \|\| echo '[^']*'`")  # where the source is, when it is built elsewhere
_ENDS = frozenset(";&|()\n")
_BEFORE = frozenset({"if", "then", "else", "do", "{", "!", "exec", "time", "env", "nice", "command", "@", "-"})
_SHELLS = frozenset({"sh", "bash", "dash", "ksh", "zsh"})
_LAUNCHERS = frozenset({"ccache", "sccache", "distcc", "icecc", "buildcache", "libtool"})
_ARCHIVER = re.compile(r"(?:[\w.]+-)*(?:gcc-)?(?:ar|libtool)(?:-[\d.]+)?(?:\.exe)?")
_NO_LINK = frozenset({"-c", "-S", "-E", "-M", "-MM", "-fsyntax-only"})
_WITH_VALUE = frozenset({"-o", "-I", "-D", "-U", "-L", "-l", "-include", "-imacros", "-isystem", "-iquote", "-idirafter", "-MF", "-MT", "-MQ", "-x", "-arch", "-framework", "-Xlinker", "-T", "-u"})
_SHARED = frozenset({"-shared", "-dynamiclib", "-bundle", "-module", "-r"})
PROGRAM, SHARED, STATIC = "executable", "shared library", "static library"


@dataclass(frozen=True)
class Made:
    """A program or a library."""

    path: str  # whole
    type: str
    folder: str  # where make runs the command
    name: str  # as make's rule and the command call it
    parts: tuple[str, ...] = ()  # the files it is linked from, whole


@dataclass
class Planned:
    entries: list[dict] = field(default_factory=list)  # as in a compile_commands.json
    made: list[Made] = field(default_factory=list)
    is_cut: bool = False  # what comes next needs a file that only a real run makes

    def sources_of(self, made: Made) -> tuple[str, ...]:
        """The files compiled for it, those of its own archives too."""
        by_object: dict[str, list[str]] = {}
        for entry in self.entries:
            source = _whole(entry["directory"], entry["file"])
            if entry.get("output"):  # another program's list of commands may not say it
                by_object.setdefault(_whole(entry["directory"], entry["output"]), []).append(source)
        parts = {one.path: one.parts for one in self.made}
        found, seen, left = [], {made.path}, list(made.parts)
        while left:
            part = left.pop(0)
            if part in seen:
                continue
            seen.add(part)
            found += [part] if part.endswith(_SOURCES) else by_object.get(part, [])
            left += parts.get(part, ())
        return tuple(dict.fromkeys(found))


def planned(lines: Iterable[str], folder: str) -> Planned:
    """`folder`: where make was started."""
    plan, folders = Planned(), [folder]
    for line in _joined(lines):
        plan.is_cut = plan.is_cut or "*** No rule to make target" in line
        if move := MOVES.match(line):
            folders = [*folders, move["folder"]] if move["how"] == "Entering" else folders[:-1] or [folder]
            continue
        at = folders[-1]
        for words in _commands(line):
            if words[0] == "cd" and len(words) == 2:
                at = _whole(at, words[1])
            elif compiler := _from_compiler(words):
                _compiled(plan, compiler, at)
            elif _ARCHIVER.fullmatch(posixpath.basename(words[0])):
                _archived(plan, words, at)
    return plan


def _joined(lines: Iterable[str]) -> Iterator[str]:
    before = ""
    for line in lines:
        if line.endswith("\\"):
            before += line[:-1] + " "
        else:
            yield before + line
            before = ""
    if before:
        yield before


def _commands(line: str) -> Iterator[list[str]]:
    """Each simple command of a line of shell, without what it sets, sends elsewhere or waits for."""
    reader = shlex.shlex(_AUTOMAKE.sub("", line), posix=True, punctuation_chars=";&|()<>")
    reader.whitespace_split, reader.commenters = True, ""
    words: list[str] = []
    skips = False
    try:
        for word in reader:
            if word and set(word) <= set("<>&") and set(word) & set("<>"):
                skips = True  # the file it is sent to
                if words and words[-1] in ("1", "2"):
                    words.pop()
            elif word and set(word) <= _ENDS:
                if kept := _plain(words):
                    yield kept
                words, skips = [], False
            elif skips:
                skips = False
            else:
                words.append(word)
    except ValueError:  # a quote left open: no command of ours
        return
    if kept := _plain(words):
        yield kept


def _plain(words: list[str]) -> list[str]:
    while words and (words[0] in _BEFORE or re.match(r"\w+=", words[0])):
        words = words[1:]
    return words


def _from_compiler(words: list[str]) -> list[str]:
    """The command from the compiler on, past what launches it: ccache, `sh ./libtool --tag=CC --mode=compile`."""
    for at, word in enumerate(words):
        name = posixpath.basename(word).removesuffix(".exe")
        if is_compiler(name):
            return words[at:]
        if name not in _LAUNCHERS and name not in _SHELLS and not (at and word.startswith("-")):
            return []
    return []


def _compiled(plan: Planned, words: list[str], folder: str) -> None:
    flags, files, output = _sorted(words[1:])
    sources = [file for file in files if file.endswith(_SOURCES)]
    links = not _NO_LINK.intersection(flags)
    if "-E" in flags or {"-M", "-MM"} & set(flags) or output == "/dev/null":
        return
    for source in sources:
        others = {file for file in sources if file != source}
        made = output if output and not links else f"{posixpath.splitext(posixpath.basename(source))[0]}.o"
        plan.entries.append({"directory": folder, "file": source, "arguments": [word for word in words if word not in others], "output": made})
    if links and files:
        name = output or "a.out"
        parts = tuple(_whole(folder, file) for file in files if file.endswith((*_SOURCES, *_OBJECTS)))
        if parts:
            plan.made.append(Made(_whole(folder, name), SHARED if _SHARED & set(flags) or name.endswith(".la") else PROGRAM, folder, name, parts))


def _archived(plan: Planned, words: list[str], folder: str) -> None:
    """`ar rcs libx.a a.o b.o`"""
    files = [word for word in words[1:] if word.endswith(_OBJECTS)]
    if len(files) > 1 and files[0].endswith((".a", ".la", ".lib")):
        plan.made.append(Made(_whole(folder, files[0]), STATIC, folder, files[0], tuple(_whole(folder, file) for file in files[1:])))


def _sorted(words: list[str]) -> tuple[list[str], list[str], str]:
    """The flags, the files, and what is written."""
    flags, files, output = [], [], ""
    rest = iter(words)
    for word in rest:
        if word == "-o":
            output = next(rest, "")
        elif word in _WITH_VALUE:
            flags += [word, next(rest, "")]
        elif word.startswith("-o") and len(word) > 2 and not word.startswith("-objc"):
            output = word[2:]
        else:
            (flags if word.startswith("-") else files).append(word)
    return flags, files, output


def _whole(folder: str, path: str) -> str:
    """With "/" on Windows too, as make writes them; a path there may start with its drive."""
    return os.path.normpath(os.path.join(folder, path)).replace(os.sep, "/")
