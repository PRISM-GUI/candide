"""Mistakes in GitHub workflows, as `actionlint` finds them (https://github.com/rhysd/actionlint): a key that does not exist,
`${{ matrix.pyton }}`, an input an action does not have, a job that needs no other. It runs nothing of the project and uses no
network. In a folder the user trusts, it also reads the project's own actions and has shellcheck read the scripts, which follows what
they `source`, wherever that is."""

from __future__ import annotations

import collections
import difflib
import json
import pathlib
import subprocess
import tempfile
from typing import NamedTuple

from candide.core import programs, tools
from candide.core.process_group import OWN_GROUP, own_group, signal_group

NAME = "actionlint"
PACKAGES = ("actionlint-py", "shellcheck-py")  # what Candide installs for itself: shellcheck says what of a script is wrong
_SECONDS = 20
_MOST_LETTERS = 400  # of a message
_TRY_AGAIN = "SC1072"  # shellcheck's, after each of its other words about one script
_MOST_NAMES = 2000  # looked at for the one that was meant
_FEW_NAMES = 8  # an object's, which fit in a message
_STYLE = ("info", "style")  # shellcheck's, which no one needs under the words
_OF_ANY_SYSTEM = ("SC2336",)  # what only a system GitHub has not would do in its own way
_WARNINGS = ("runner-label", "deprecated-commands")
_OBJECT = '" is not defined in object type '
_ACTION = '" is not defined in action "'
_EXPECTED = ". expected one of "
_UNKNOWN = '" is unknown. available labels are '
_IN_A_SCRIPT = "shellcheck reported issue in this script: "


class Mistake(NamedTuple):
    line: int  # from 0
    begin: int  # letters in the line, from 0
    end: int  # excluded
    message: str
    severity: str  # "error" or "warning"


def program(root: pathlib.Path) -> str | None:
    """Candide's own, else the user's; never one that the project brought."""
    return _found(NAME, root)


def shellcheck(root: pathlib.Path) -> str | None:
    """The same for what actionlint asks about the scripts of a `run:`."""
    return _found("shellcheck", root)


def _found(name: str, root: pathlib.Path) -> str | None:
    return str(tools.executable(name)) if tools.has(name) else programs.find(name, outside=[root])


def is_workflow(path: str) -> bool:
    """Whether `path`, from the project's root, is one of the workflows GitHub runs."""
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == ".github" and parts[1] == "workflows" and len(parts[2]) > len(".yml") and parts[2].endswith((".yml", ".yaml"))


def check(program: str, shellcheck: str | None, root: pathlib.Path | None, path: str, text: str) -> list[Mistake]:
    """What is wrong in `text`, which is the file at `path`; raised `ValueError` with the program's own words when it fails.
    `root`: the project's folder, or None for the text alone, when nothing it names may be read."""
    asked = [program, "-format", "{{json .}}", "-stdin-filename", path, *_shellcheck_option(shellcheck if root else None), "-pyflakes=", "-"]
    with tempfile.TemporaryDirectory(prefix="candide-", ignore_cleanup_errors=True) as nowhere:
        code, output, errors = _said(asked, root or pathlib.Path(nowhere), text)
    if code not in (0, 1):  # 1: there are some
        raise ValueError((errors.strip().splitlines() or [f"{NAME} failed"])[-1])
    return read(output, text)


def _said(asked: list[str], folder: pathlib.Path, text: str) -> tuple[int, str, str]:
    """What it wrote; at the end of the time, what it started ends with it."""
    pipe = subprocess.PIPE
    with subprocess.Popen(asked, cwd=folder, stdin=pipe, stdout=pipe, stderr=pipe, **OWN_GROUP) as process:
        own_group(process)
        try:
            output, errors = process.communicate(text.encode(), _SECONDS)
        except BaseException:
            signal_group(process, kill=True)
            raise
    return process.returncode, output.decode(errors="replace"), errors.decode(errors="replace")


def _shellcheck_option(found: str | None) -> list[str]:
    """Empty, `-shellcheck=`, turns it off: shellcheck is not needed to read a workflow."""
    return ["-shellcheck", found] if found else ["-shellcheck="]


def read(output: str, text: str) -> list[Mistake]:
    """What the program said, in the words one can read, and where each is in `text`."""
    if not output.strip():
        return []
    lines = text.split("\n")
    mistakes: list[Mistake] = []
    scripts: list[tuple[Mistake, str]] = []
    found = json.loads(output)
    if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
        raise ValueError(f"{NAME} said something else than a list of mistakes")
    for item in found:
        if item.get("kind") == "shellcheck":
            if (script := _of_a_script(item, lines)) is not None:
                scripts.append(script)
        elif item.get("line") is not None:
            mistakes.append(_of_a_workflow(item, lines))
    return sorted([*mistakes, *_all_but_the_advice(scripts)], key=lambda each: (each.line, each.begin))


def _of_a_workflow(item: dict, lines: list[str]) -> Mistake:
    line = _line_of(item)
    begin, end = _span(item, line, lines)
    message = item.get("message") or ""
    return Mistake(line, begin, end, _readable(message), _severity(item.get("kind") or "", message))


def _line_of(item: dict) -> int:
    return max(int(item.get("line") or 1), 1) - 1


def _span(item: dict, line: int, lines: list[str]) -> tuple[int, int]:
    """Where the word it is about starts and ends in the line; a column of 0, the whole line."""
    column = int(item.get("column") or 0)
    if column <= 0:
        return 0, len(lines[line]) if line < len(lines) else 0
    begin, end = column - 1, max(int(item.get("end_column") or 0), column)
    if item.get("kind") == "expression" and line < len(lines):  # there, where it begins is in bytes, and where it ends is not
        begin = len(lines[line].encode()[:begin].decode(errors="ignore"))
    return begin, end


def _severity(kind: str, message: str) -> str:
    """What runs in a warning may still be wrong: `is potentially untrusted` is what whoever opened the pull request wrote."""
    return "warning" if kind in _WARNINGS or "is potentially untrusted" in message else "error"


def _readable(message: str) -> str:
    """A message of hundreds of names, cut to those that matter: the one meant, or those to choose from."""
    for said in (_property, _input, _key, _label):
        if (short := said(message)) is not None:
            return short
    return message[: _MOST_LETTERS]


def _property(message: str) -> str | None:
    """`property "pyton" is not defined in object type {python: number}`"""
    if not message.startswith('property "') or _OBJECT not in message:
        return None
    name, _, said = message[len('property "') :].partition(_OBJECT)
    return _suggested(f'"{name}" is not defined', name, _names_of(said))


def _names_of(object_type: str) -> list[str]:
    inside = object_type.strip().removeprefix("{").removesuffix("}")
    return [part.partition(":")[0].strip() for part in inside.split(";") if part.strip()]


def _input(message: str) -> str | None:
    """`input "fetch_depth" is not defined in action "actions/checkout@v4". available inputs are "clean", …`"""
    if not message.startswith('input "') or _ACTION not in message:
        return None
    name, _, said = message[len('input "') :].partition(_ACTION)
    action, there, names = said.partition('". available inputs are ')
    if not there:
        return None
    return _suggested(f'{action} has no input "{name}"', name, _quoted(names))


def _key(message: str) -> str | None:
    """`unexpected key "branchs" for "push" section. expected one of "branches", …`"""
    if not message.startswith('unexpected key "') or _EXPECTED not in message:
        return None
    name, _, said = message[len('unexpected key "') :].partition('" for ')
    section, there, names = said.partition(_EXPECTED)
    if not there:
        return None
    return _suggested(f'unexpected key "{name}" for {section}', name, _quoted(names))


def _label(message: str) -> str | None:
    """`label "ubuntu-latst" is unknown. available labels are "windows-latest", …`"""
    if not message.startswith('label "') or _UNKNOWN not in message:
        return None
    name, _, names = message[len('label "') :].partition(_UNKNOWN)
    return _suggested(f'label "{name}" is unknown', name, _quoted(names))


def _quoted(names: str) -> list[str]:
    """The names of what the message says next; a name holds no quote."""
    return names.split('"')[1::2]


def _suggested(before: str, name: str, names: list[str]) -> str:
    if closest := difflib.get_close_matches(name, names[:_MOST_NAMES], n=1):
        return f'{before}: did you mean "{closest[0]}"?'
    return f"{before}: there is {', '.join(names)}" if names and len(names) <= _FEW_NAMES else before


def _of_a_script(item: dict, lines: list[str]) -> tuple[Mistake, str] | None:
    """shellcheck's own words of a `run:`: where in the file its place is, and what it says."""
    said = _said_in_a_script(item.get("message") or "")
    if said is None or said[1] in _STYLE or said[0] in _OF_ANY_SYSTEM:
        return None
    code, severity, in_script, string = said
    line = _in_the_file(item, lines, in_script)
    begin, end = _span(item, line, lines) if line == _line_of(item) else _words_of(lines[line])
    return Mistake(line, begin, end, f"{string} ({code})", severity), code


def _words_of(line: str) -> tuple[int, int]:
    return len(line) - len(line.lstrip()), len(line.rstrip())


def _said_in_a_script(message: str) -> tuple[str, str, int, str] | None:
    """`SC1050:error:7:1: Expected 'then'` of a message: its code, its severity, and its line in the script."""
    if _IN_A_SCRIPT not in message:
        return None
    code, _, rest = message.partition(_IN_A_SCRIPT)[2].partition(":")
    severity, _, rest = rest.partition(":")
    line, _, rest = rest.partition(":")
    _column, _, said = rest.partition(":")
    if not code.startswith("SC") or not line.strip().isdigit():
        return None
    return code, severity, int(line), said.strip()


def _in_the_file(item: dict, lines: list[str], in_script: int) -> int:
    """A line of a `run: |` block is the file's line of `run` plus ours; a folded block, and a line the file has not, is that one."""
    run = _line_of(item)
    return run + in_script if _keeps_its_lines(lines, run) and run + in_script < len(lines) else run


def _keeps_its_lines(lines: list[str], run: int) -> bool:
    """`|` for a block that keeps the lines of the script as they are, `>` for one folded into the line of `run:`."""
    line = lines[run] if 0 <= run < len(lines) else ""
    said = line.partition("run:")[2].strip()
    return said.startswith("|")


def _all_but_the_advice(scripts: list[tuple[Mistake, str]]) -> list[Mistake]:
    """`Fix any mentioned problems and try again` says nothing a mistake of the same line does not."""
    scripts = list(dict.fromkeys(scripts))
    per_line = collections.Counter(each.line for each, _code in scripts)
    return [each for each, code in scripts if code != _TRY_AGAIN or per_line[each.line] == 1]
