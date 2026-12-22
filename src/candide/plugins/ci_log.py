"""A CI job's log: what matters of it, and the errors it reports as facts on the workspace's files."""

import pathlib
import re
from collections.abc import Callable, Iterable

from candide.core.ansi import strip_ansi
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range

SOURCE = "ci"
_TIME = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
# Where GitHub's machines put the project: /home/runner/work/PRISM/PRISM/, D:\a\PRISM\PRISM\
_CHECKOUT = re.compile(r"(?:/(?:home/runner|Users/runner|__w)(?:/work)?|[A-Za-z]:[\\/]a)[\\/]([^\\/\s]+)[\\/]\1[\\/]")
_FILE = r"(?P<file>[\w.+-][^\s:()]*|\.{1,2}/[^\s:()]+)"
_ERRORS = [
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?:(?P<col>\d+):)? (?:fatal )?(?:error|ERROR): (?P<message>.+)$"),
    re.compile(rf"^{_FILE}\((?P<line>\d+)(?:,(?P<col>\d+))?\): (?:fatal )?error (?P<message>.+)$"),  # MSVC
    re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^\s:]+\.py):(?P<line>\d+):(?P<col>) (?P<message>\w*(?:Error|Exception|Failed|Exit)\b.*)$"),
]


def failure_lines(raw: str) -> list[str]:
    """`gh run view --job --log-failed`'s lines up to the last error, without the job, the step and
    the time in front of each, and with the project's files named from its root."""
    lines = [_CHECKOUT.sub("", _TIME.sub("", line.split("\t", 2)[-1])) for line in raw.splitlines()]
    last = next((i for i in reversed(range(len(lines))) if lines[i].startswith("##[error]")), len(lines) - 1)
    return lines[: last + 1]


def diagnostics(job: str, lines: Iterable[str], is_file: Callable[[str], bool]) -> dict[str, list[Fact]]:
    """The errors on files `is_file` accepts, by file, each once."""
    found: dict[str, dict[tuple, Fact]] = {}
    said = ""  # pytest's first "E" line, which says more than the exception's name after it
    for line in lines:
        text = strip_ansi(line).removeprefix("##[error]").strip()
        if text.startswith("E  "):
            said = said or text[1:].strip()
        match = next(filter(None, (pattern.match(text) for pattern in _ERRORS)), None)
        explained, said = said, "" if match else said
        path = _in_workspace(match["file"]) if match else ""
        if not path or not is_file(path):
            continue
        at = Position(max(int(match["line"]) - 1, 0), max(int(match["col"] or 1) - 1, 0))
        message = f"CI, {job}: {explained or match['message']}"
        fact = Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, message, data={"severity": "error"})
        found.setdefault(path, {}).setdefault((at, message), fact)
    return {path: list(facts.values()) for path, facts in found.items()}


def _in_workspace(file: str) -> str:
    """A compiler names files from its build folder: "../src/a.cpp" is "src/a.cpp". "" for one that
    is not named from the project."""
    parts = pathlib.PurePosixPath(file.replace("\\", "/")).parts
    while parts and parts[0] == "..":
        parts = parts[1:]
    return "" if not parts or parts[0] == "/" or ":" in parts[0] or ".." in parts else "/".join(parts)
