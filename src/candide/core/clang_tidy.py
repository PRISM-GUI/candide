"""clang-tidy over the files of a build: what it is given, what it says, and the program that runs several at once, each of which
takes seconds: `python -m candide.core.clang_tidy FOLDER HOW_MANY clang-tidy ...`, FOLDER with a compile_commands.json of the files.

https://clang.llvm.org/extra/clang-tidy/"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed

from candide.core import programs, tools
from candide.core.compile_flags import entry_words, split_command, without_outputs
from candide.core.facts import Fact

NAME = "clang-tidy"
SETTINGS = ".clang-tidy"
COMMANDS = "compile_commands.json"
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
    ours = tools.executable(NAME)
    return programs.find(NAME, outside=[project]) or (str(ours) if ours.is_file() else None)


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


def once(facts: Iterable[Fact]) -> list[Fact]:
    """A template says the same of each type it is used with, naming the type."""
    return list({(fact.location, _check(fact)): fact for fact in reversed(list(facts))}.values())[::-1]


def _check(fact: Fact) -> str:
    said = _CHECK.search(fact.message)
    return said[1] if said else fact.message


def _said(entry: dict, tidy: list[str], folder: str) -> list[str]:
    path = os.path.normpath(os.path.join(entry["directory"], entry["file"]))
    ended = subprocess.run([*tidy, "-p", folder, path], cwd=entry["directory"], capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False)
    lines = [_whole(line, entry["directory"]) for line in ended.stdout.splitlines() if not _COUNTS.match(line)]
    if not lines and ended.returncode:
        return [f"{path}: {line}" for line in ended.stderr.splitlines() if not _COUNTS.match(line)][:20]
    return lines


def _whole(line: str, folder: str) -> str:
    """Files are named from where each one is compiled."""
    match = _RELATIVE.match(line)
    return f"{os.path.normpath(os.path.join(folder, match['file']))}{line[match.start('rest'):]}" if match else line


def run_all(folder: str, at_once: int, tidy: list[str], say=print) -> None:
    entries: Iterable[dict] = json.loads((pathlib.Path(folder) / COMMANDS).read_text(encoding="utf-8"))
    with ThreadPoolExecutor(at_once) as pool:
        running = {pool.submit(_said, entry, tidy, folder): entry for entry in entries}
        for number, done in enumerate(as_completed(running), 1):
            say("\n".join([f"[{number}/{len(running)}] {os.path.basename(running[done]['file'])}", *done.result()]), flush=True)


if __name__ == "__main__":
    run_all(sys.argv[1], int(sys.argv[2]), sys.argv[3:])
