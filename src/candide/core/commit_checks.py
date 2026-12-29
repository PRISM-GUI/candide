"""What `pre-commit run` says of a project's files: which hooks passed, which failed, and what each found where. Read here so that
a commit the hooks refused says all of it, and so that the same text can be read without a commit."""

from __future__ import annotations

import re
from typing import NamedTuple

from candide.core.ansi import strip_ansi

CONFIG = ".pre-commit-config.yaml"
MOST_PROBLEMS = 500
PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"
_STATUSES = {"Passed": PASSED, "Failed": FAILED, "Skipped": SKIPPED}
_NO_FILES = "no files to check"
_HOOK_ID = "- hook id: "
_CHANGED = "- files were modified by this hook"
_BULLET = "- "
_ENTRY_ERROR = "[ERROR]"
_MOST_NAMES = 3
_LEAST_DOTS = 3
# `path:line:col: words` and `path:line: words`: a path has no colon but that of a Windows drive, so a URL is no path.
_DRIVE = r"(?:[A-Za-z]:(?:\\|/(?!/)))?"  # a path begins with its drive on Windows, `C:\src\a.py` or `C:/src/a.py`
_LOCATED = re.compile(rf"^(?P<path>{_DRIVE}[^:\s][^:]*[^:\s]):(?P<line>\d+):(?:(?P<column>\d+):)? (?P<message>\S.*)$")
# Where it is, the words about it just above: check-yaml's, then that of ruff, rustc and clippy.
_IN_PLACES = (
    re.compile(r'^\s*in "(?P<path>[^"]+)", line (?P<line>\d+), column (?P<column>\d+)$'),
    re.compile(rf"^ *--> (?P<path>{_DRIVE}[^:]+):(?P<line>\d+):(?P<column>\d+)$"),
)
# check-json's: the place after the words.
_IN_JSON = re.compile(rf"^(?P<path>{_DRIVE}[^:]+): (?P<message>Failed to json decode \(.*: line (?P<line>\d+) column (?P<column>\d+) \(char \d+\)\))$")


class Problem(NamedTuple):
    """Something a hook found, at a line and a column of a file of the project: both from 0."""

    path: str
    line: int
    column: int  # 0 when the hook does not say which
    message: str
    hook: str  # the id of the hook that found it


class Hook(NamedTuple):
    """One check of a run: its name in the configuration, its id, and what it said."""

    name: str
    id: str
    status: str  # PASSED, FAILED or SKIPPED
    changed_files: bool
    lines: tuple[str, ...]  # what it said, without the lines that describe it


def hooks_of(output: str) -> list[Hook]:
    """Each check the run made, in the order it made them; [] when the output is not pre-commit's."""
    hooks: list[Hook] = []
    said: list[str] = []
    width = 0  # pre-commit ends all of them in the same column: a hook's own line that looks like one does not
    for line in _lines(output):
        if (found := _entry(line)) is not None and (not width or len(line) == width or not line.isascii()):
            width = width or (len(line) if line.isascii() else 0)
            if hooks:
                hooks[-1] = hooks[-1]._replace(lines=tuple(said))
            hooks.append(found)
            said = []
        elif hooks:
            _read(hooks, said, line)
    if hooks:
        hooks[-1] = hooks[-1]._replace(lines=tuple(said))
    return hooks


def another(output: str) -> Hook:
    """What a hook that is not pre-commit's said, to find the places in it."""
    return Hook("", "", FAILED, False, tuple(line for line in _lines(output) if line))


def problems_of(hooks: list[Hook]) -> list[Problem]:
    """What the failed hooks found, one for each place and message, at most MOST_PROBLEMS of them."""
    found: list[Problem] = []
    seen: set[tuple[str, int, str]] = set()
    for hook in hooks:
        if hook.status != FAILED:
            continue
        for problem in _problems_of(hook):
            if (problem.path, problem.line, problem.message) in seen:
                continue
            seen.add((problem.path, problem.line, problem.message))
            found.append(problem)
            if len(found) >= MOST_PROBLEMS:
                return found
    return found


def summary(hooks: list[Hook], output: str) -> str:
    """One short sentence for the status bar: which hooks found something, which changed files, or that all passed."""
    if not hooks:
        return _last_word(output)
    failed = [hook for hook in hooks if hook.status == FAILED]
    if not failed:
        counted = len([hook for hook in hooks if hook.status != SKIPPED])
        return f"All {counted} check{'s' if counted > 1 else ''} passed" if counted else "No check ran"
    with_problems = {problem.hook for problem in problems_of(hooks)}
    finders = [hook.id for hook in failed if not hook.changed_files or hook.id in with_problems]
    changers = [hook.id for hook in failed if hook.changed_files and hook.id not in with_problems]
    return ", ".join(part for part in (_found(finders), _changed(changers)) if part)


def _lines(output: str) -> list[str]:
    """Each line as it shows: without the colours, and without what ends it. Five megabytes are read at once."""
    return [(strip_ansi(line) if "\x1b" in line or "\r" in line else line).rstrip() for line in output.split("\n")]


def _entry(line: str) -> Hook | None:
    """The hook a line starts: its name, dots, and how it ended."""
    if not line or line[0] in " \t-":
        return None
    for ending, status in _STATUSES.items():
        if line.endswith(ending):
            break
    else:
        return None
    head = line[: -len(ending)]
    if head.endswith(")"):  # `(no files to check)`, between the dots and the end
        opened = head.rfind("(")
        if opened < 0 or head[opened + 1 : -1] != _NO_FILES:
            return None
        head = head[:opened]
    dots = len(head) - len(head.rstrip("."))
    name = head[: len(head) - dots].rstrip()
    return Hook(name, name, status, False, ()) if dots >= _LEAST_DOTS and name else None


def _read(hooks: list[Hook], said: list[str], line: str) -> None:
    """Adds to `said` what the hook that runs now said: its id or what it changed goes to the hook itself."""
    if line.startswith(_HOOK_ID):
        hooks[-1] = hooks[-1]._replace(id=line[len(_HOOK_ID) :].strip())
    elif line.startswith(_CHANGED):
        hooks[-1] = hooks[-1]._replace(changed_files=True)
    elif line and not line.startswith(_BULLET):
        said.append(line)


def _problems_of(hook: Hook) -> list[Problem]:
    """Where the words of a hook are: `path:line:col: words`, or a line of its own for the place."""
    found: list[Problem] = []
    said = ""
    for line in hook.lines:
        if (place := _in_place(line)) is not None:
            found.append(Problem(*place, said, hook.id))
            said = ""
            continue
        said = line
        if (located := _located(line)) is not None:
            found.append(Problem(*located, hook.id))
    return found


def _in_place(line: str) -> tuple[str, int, int] | None:
    found = next((found for each in _IN_PLACES if (found := each.match(line))), None)
    if found is None:
        return None
    return found["path"], max(int(found["line"]) - 1, 0), max(int(found["column"]) - 1, 0)


def _located(line: str) -> tuple[str, int, int, str] | None:
    found = _LOCATED.match(line) or _IN_JSON.match(line)
    if found is None or "://" in found["path"]:
        return None
    column = found["column"]
    return (
        found["path"],
        max(int(found["line"]) - 1, 0),
        max(int(column) - 1, 0) if column else 0,
        found["message"].strip(),
    )


def _found(ids: list[str]) -> str:
    return f"{_names(ids)} found something" if ids else ""


def _changed(ids: list[str]) -> str:
    return f"{_names(ids)} changed files: look at them, then commit again" if ids else ""


def _names(ids: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`, and `a, b, c and 2 more`."""
    if len(ids) > _MOST_NAMES:
        return f"{', '.join(ids[:_MOST_NAMES])} and {len(ids) - _MOST_NAMES} more"
    return " and ".join([", ".join(ids[:-1]), ids[-1]]) if len(ids) > 1 else ids[0]


def _last_word(output: str) -> str:
    """Of output that is not pre-commit's: its last error without its mark, else its last line."""
    lines = [line.strip() for line in _lines(output)]
    errors = [line for line in lines if line.startswith(_ENTRY_ERROR)]
    if errors:
        return errors[-1][len(_ENTRY_ERROR) :].strip()
    said = [line for line in lines if line]
    return said[-1] if said else ""
