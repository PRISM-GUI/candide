"""clang-tidy over the files of a build: what it is given, what it says, and the program that runs several at once, each of which
takes seconds: `python -m candide.core.clang_tidy FOLDER HOW_MANY clang-tidy ...`, FOLDER with a compile_commands.json of the files.

https://clang.llvm.org/extra/clang-tidy/"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed

from candide.core import programs, tidy_fixes, tools
from candide.core.compile_flags import entry_words, split_command, without_outputs
from candide.core.facts import Fact
from candide.core.told_once import once_by

NAME = "clang-tidy"
SETTINGS = ".clang-tidy"
COMMANDS = "compile_commands.json"
FIXES = "fixes.json"  # what each of them would change, for the plugin to read before the folder goes
NONE = f"{NAME}, which looks for mistakes in C and C++, is not installed: File > Set Up Tools has it"
# For a project that says nothing: likely mistakes and slow code, no matter of taste. Left out: those that are wrong more often than not.
_CHECKS = ",".join([
    "-*", "clang-analyzer-*", "bugprone-*", "performance-*", "-bugprone-easily-swappable-parameters", "-bugprone-narrowing-conversions",
    "-bugprone-implicit-widening-of-multiplication-result", "-bugprone-unchecked-optional-access", "-bugprone-exception-escape", "-bugprone-macro-parentheses",
    "-bugprone-invalid-enum-default-initialization", "-bugprone-throwing-static-initialization", "-performance-enum-size",
    "-bugprone-reserved-identifier", "-bugprone-random-generator-seed", "-performance-avoid-endl",
])
_NOT_READ = re.compile(r": (?:fatal )?error: .*\[clang-diagnostic-[^\]]*\]$")  # what GCC takes and clang does not
_CHECK = re.compile(r"\[([^\]\s]+)\]$")
_RELATIVE = re.compile(r"^(?P<file>[^\s:/\\<][^:]*)(?P<rest>:\d+:\d+: (?:warning|error|note): )")
_COUNTS = re.compile(r"^\d+ warnings? (?:generated|treated as errors?)|^Suppressed |^Use -(?:header-filter|system-headers)|^Error while processing ")


def program(project: pathlib.Path) -> str | None:
    """The user's own, else the one Candide installed for itself."""
    return programs.find(NAME, outside=[project]) or (str(tools.executable(NAME)) if tools.has(NAME) else None)


def arguments(tidy: str, *, has_settings: bool) -> list[str]:
    """`has_settings`: the project says what to look for. Every header: they are named as each file includes them, which no
    pattern can tell from a library's."""
    return [tidy, "--quiet", "--header-filter=.*", *([] if has_settings else [f"--checks={_CHECKS}"])]


def commands_of(entries: Mapping[str, dict], paths: Collection[str]) -> list[dict]:
    """For `paths`, those of a compile_commands.json, without what writes files."""
    told = []
    for path in paths:
        entry = entries[path]
        compiler, flags = split_command(entry_words(entry))
        told.append({"directory": entry["directory"], "file": entry["file"], "arguments": [compiler, *without_outputs(flags)]})
    return told


def not_read(line: str) -> bool:
    """clang stumbled there: the compiler of the project is another one."""
    return _NOT_READ.search(line) is not None  # not of a flag it does not know, which begins the line: it reads on


def files_not_read(lines: Iterable[str]) -> set[str]:
    return {re.split(r":\d+:", line, maxsplit=1)[0] for line in lines if not_read(line)}


def once(facts: Iterable[Fact]) -> list[Fact]:
    """A template says the same of each type it is used with, naming the type."""
    return once_by(facts, lambda fact: (fact.location, _check(fact)))


def _check(fact: Fact) -> str:
    said = _CHECK.search(fact.message)
    return said[1] if said else fact.message


def _said(entry: dict, tidy: list[str], folder: str, texts: Callable[[str], bytes | None]) -> tuple[list[str], list[tidy_fixes.Fix]]:
    """What it says of one file, and what it would change there."""
    path = os.path.normpath(os.path.join(entry["directory"], entry["file"]))
    descriptor, export = tempfile.mkstemp(dir=folder, prefix="fixes-", suffix=".yaml")
    os.close(descriptor)
    try:
        ended = subprocess.run(
            [*tidy, f"--export-fixes={export}", "-p", folder, path], cwd=entry["directory"], capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False
        )
        fixes = _exported(export, texts)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(export)
    lines = [_whole(line, entry["directory"]) for line in ended.stdout.splitlines() if not _COUNTS.match(line)]
    if not lines and ended.returncode:
        return [f"{path}: {line}" for line in ended.stderr.splitlines() if not _COUNTS.match(line)][:20], fixes
    return lines, fixes


def _exported(export: str, texts: Callable[[str], bytes | None]) -> list[tidy_fixes.Fix]:
    """None of them when it cannot be read: the lines it printed are what matters."""
    try:
        return tidy_fixes.read(pathlib.Path(export).read_text(encoding="utf-8", errors="replace"), texts)
    except OSError:
        return []


class _Texts:
    """The files an export names, read once: a header is named by each file that includes it."""

    def __init__(self) -> None:
        self._read: dict[str, bytes | None] = {}
        self._lock = threading.Lock()

    def __call__(self, path: str) -> bytes | None:
        with self._lock:
            if path in self._read:
                return self._read[path]
        try:
            data = pathlib.Path(path).read_bytes()
        except OSError:
            data = None
        with self._lock:
            return self._read.setdefault(path, data)


def _whole(line: str, folder: str) -> str:
    """Files are named from where each one is compiled."""
    match = _RELATIVE.match(line)
    return f"{os.path.normpath(os.path.join(folder, match['file']))}{line[match.start('rest'):]}" if match else line


def run_all(folder: str, at_once: int, tidy: list[str], say=print) -> None:
    entries: Iterable[dict] = json.loads((pathlib.Path(folder) / COMMANDS).read_text(encoding="utf-8"))
    texts, found = _Texts(), []
    with ThreadPoolExecutor(at_once) as pool:
        running = {pool.submit(_said, entry, tidy, folder, texts): entry for entry in entries}
        for number, done in enumerate(as_completed(running), 1):
            lines, fixes = done.result()
            found += fixes
            say("\n".join([f"[{number}/{len(running)}] {os.path.basename(running[done]['file'])}", *lines]), flush=True)
    _keep_fixes(folder, each_once(found))


def each_once(fixes: Iterable[tidy_fixes.Fix]) -> list[tidy_fixes.Fix]:
    """A header says the same to each file that includes it."""
    return once_by(fixes, lambda fix: (fix.path, fix.line, fix.column, fix.check))


def _keep_fixes(folder: str, fixes: list[tidy_fixes.Fix]) -> None:
    """A list of lists, which a NamedTuple is once JSON writes it."""
    try:
        (pathlib.Path(folder) / FIXES).write_text(json.dumps([list(fix) for fix in fixes]), encoding="utf-8")
    except OSError:  # the diagnostics are said already: no fix is no reason to lose them
        pass


if __name__ == "__main__":
    run_all(sys.argv[1], int(sys.argv[2]), sys.argv[3:])
