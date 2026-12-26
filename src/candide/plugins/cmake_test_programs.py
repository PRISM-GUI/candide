"""What to build to run a CMake test: the targets whose programs its command names, instead of the whole project."""

from __future__ import annotations

import pathlib
import re

from candide.plugins.build_model import BuildModel, ReadText, Test

_ADD_TEST = re.compile(r'^\s*add_test\((?:\[(=*)\[(.*?)\]\1\]|"([^"]*)"|([^\s"()]+))((?: "[^"\n]*")+)', re.MULTILINE)
_WORD = re.compile(r'"([^"]*)"')
_SUBDIRS = re.compile(r'^\s*subdirs\("([^"]+)"\)', re.MULTILINE)


def targets_of_tests(model: BuildModel, names: list[str], read_text: ReadText) -> list[str]:
    """[] when a command names no program of the build, a Python script say: what that needs is not known. The program may
    come after another that starts it: mpirun, valgrind, a script."""
    made = {model.folder / file: target.name for target in model.targets if target.type == "executable" for file in target.filenames}
    asked = [test for test in model.tests if test.name in names]
    if len(asked) < len(names) or any(test.brings_others for test in asked):
        return []
    # ctest gives no command for a program that is not built yet
    written = {} if all(test.command for test in asked) else _written_commands(model.folder, read_text)
    found = [_named(made, model.folder, test, test.command or written.get(test.name, ())) for test in asked]
    return sorted(set().union(*found)) if all(found) else []


def _named(made: dict[pathlib.Path, str], build: pathlib.Path, test: Test, command: tuple[str, ...]) -> set[str]:
    runs_in = build / test.folder
    return {made[program] for word in command if (program := runs_in / word) in made}


def _written_commands(folder: pathlib.Path, read_text: ReadText) -> dict[str, tuple[str, ...]]:
    """Test -> its command, from the files that CMake writes for ctest."""
    commands: dict[str, tuple[str, ...]] = {}
    seen: set[pathlib.Path] = set()
    waiting = [folder]
    while waiting:
        now = waiting.pop()
        if now in seen or not now.is_relative_to(folder):
            continue
        seen.add(now)
        text = read_text(now / "CTestTestfile.cmake") or ""
        commands.update({bracketed or quoted or bare: tuple(_WORD.findall(words)) for _, bracketed, quoted, bare, words in _ADD_TEST.findall(text)})
        waiting += [now / name for name in _SUBDIRS.findall(text) if ".." not in pathlib.PurePath(name).parts]
    return commands
