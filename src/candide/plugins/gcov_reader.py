"""Run as a program of its own: reads a build folder's coverage counters with gcov, every file at
once, and writes which lines ran as JSON: {file: [[lines run], [lines missed]]}, from 1.

    gcov_reader.py <project> <build folder> <report> <gcov> [its arguments...]

gcov's text output and not its JSON: clang's has only the text. Not gcovr: on a project of 800
objects it takes minutes where this takes seconds."""

import concurrent.futures
import json
import os
import pathlib
import re
import subprocess
import sys

_LINE = re.compile(rb"\s*([^:\s]+)\s*:\s*(\d+):(.*)")
_NEVER = (b"#", b"=")  # "#####" not run, "=====" not run and only an exception leads there
_AT_ONCE = 8  # objects a gcov: starting one costs as much as reading a small object

Runs = dict[str, dict[int, bool]]


def lines_run(output: bytes) -> Runs:
    """A template's line comes once an instance: it ran when one of them did."""
    files: Runs = {}
    lines: dict[int, bool] = {}
    for text in output.splitlines():
        found = _LINE.match(text)
        if found is None:
            continue
        count, number, rest = found.groups()
        if number == b"0":
            if rest.startswith(b"Source:"):
                lines = files.setdefault(os.fsdecode(rest[len(b"Source:"):]), {})
        elif count != b"-":
            line = int(number)
            lines[line] = lines.get(line, False) or not count.startswith(_NEVER)
    return files


def _read(gcov: list[str], project: str, folder: str, objects: list[str]) -> tuple[Runs, str]:
    around = pathlib.Path(project).parent.as_posix()  # on Windows it compares the text, and the files' names have `/`
    argv = [*gcov, "-t", "-r", "-s", around, *objects]
    done = subprocess.run(argv, cwd=folder, capture_output=True)
    return lines_run(done.stdout), done.stderr.decode(errors="replace").strip()


def _path(name: str, project: str, folder: str) -> pathlib.PurePath:
    """Meson compiles `../src/a.c`, from the build folder; CMake `/home/me/project/src/a.c`, which gcov tells from
    the project's parent: it leaves out what stays absolute, and so the system's headers."""
    beside = os.path.join(os.path.dirname(project), name)
    known = name.startswith(os.path.basename(project) + "/") and os.path.exists(beside)
    return pathlib.PurePath(os.path.normpath(beside if known else os.path.join(folder, name)))


def merged(parts: list[Runs], project: str, folder: str) -> Runs:
    """By path in the project; not what is generated in the build folder, nor the subprojects."""
    out: Runs = {}
    for part in parts:
        for name, lines in part.items():
            path = _path(name, project, folder)
            if path.is_relative_to(folder) or not path.is_relative_to(project):
                continue
            inside = path.relative_to(project)
            if inside.parts[0] == "subprojects":
                continue
            known = out.setdefault(inside.as_posix(), {})
            for line, ran in lines.items():
                known[line] = known.get(line, False) or ran
    return out


def main(project: str, folder: str, report: str, *gcov: str) -> None:
    objects = [str(notes) for notes in pathlib.Path(folder).rglob("*.gcno")]
    chunks = [objects[at : at + _AT_ONCE] for at in range(0, len(objects), _AT_ONCE)]
    with concurrent.futures.ProcessPoolExecutor() as pool:
        count = len(chunks)
        answers = list(pool.map(_read, [list(gcov)] * count, [project] * count, [folder] * count, chunks))
    lines = merged([runs for runs, _error in answers], project, folder)
    if not lines or any(error and not runs for runs, error in answers):
        errors = [error for _runs, error in answers if error]
        sys.exit(errors[0].splitlines()[-1] if errors else "no line of the project was counted")
    told = {
        path: [sorted(n for n, ran in runs.items() if ran), sorted(n for n, ran in runs.items() if not ran)]
        for path, runs in lines.items()
    }
    pathlib.Path(report).write_text(json.dumps(told), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
