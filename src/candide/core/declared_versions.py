"""A version control that is not git, described by a small TOML file: what its program prints for the files that differ
from the last commit and for the history, and the commands to read, commit, add, discard, show, branch, update and send.
Ours are in the package; the user's own go in the same folder beside settings.toml, and one with the name of ours takes
its place."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

import pydantic

from candide.core.extensions import read_all
from candide.core.workspace import names_a_project_file

KIND = "versions"
GIT = ".git"
_PATHS = "{paths}"
_FILLED = ("count", "path", "message", "commit")  # in a word; a word with "{paths}" is one word for each path
COMMITTED = ("M", "A", "D")  # the letters of a change the control made itself: a commit may take one
_SAID = {
    "missing": "is missing",
    "extra_forbidden": "is not one a version control's file has",
    "list_type": "is one or more words, as [\"status\", \"-0\"]",
}


@dataclass(frozen=True)
class Commit:
    """A commit as the program lists it: its date is the text it wrote."""

    sha: str
    author: str
    date: str
    subject: str


class Changes(pydantic.BaseModel):
    """What the files that differ from the last commit are, in the program's output."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    command: list[str]  # run in the project's folder
    pattern: str
    separator: str = "\n"  # between two of them
    letters: dict[str, str] = {}  # to Candide's: M changed, A added, D deleted, ? not followed

    @pydantic.field_validator("command")
    @classmethod
    def _some_words(cls, words: list[str]) -> list[str]:
        return _words(words)

    @pydantic.field_validator("pattern")
    @classmethod
    def _a_letter_and_a_path(cls, pattern: str) -> str:
        return _named(pattern, "letter", "path")


class History(pydantic.BaseModel):
    """What the commits are, one line each, in the program's output."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    command: list[str]  # "{count}" is how many
    pattern: str

    @pydantic.field_validator("command")
    @classmethod
    def _some_words(cls, words: list[str]) -> list[str]:
        return _words(words)

    @pydantic.field_validator("pattern")
    @classmethod
    def _a_commit(cls, pattern: str) -> str:
        return _named(pattern, "commit", "subject")


class Commands(pydantic.BaseModel):
    """What may be done with a file or with the working copy; each is optional but `text`."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    text: list[str]  # the file as it was committed
    commit: list[str] | None = None  # "{message}" and "{paths}"
    add: list[str] | None = None
    discard: list[str] | None = None
    show: list[str] | None = None  # the diff of "{commit}"
    branch: list[str] | None = None  # the branch checked out
    update: list[str] | None = None  # what the others sent
    send: list[str] | None = None  # what is committed here

    @pydantic.field_validator("*")
    @classmethod
    def _some_words(cls, words: list[str] | None) -> list[str] | None:
        return None if words is None else _words(words)


class DeclaredVersion(pydantic.BaseModel):
    """One version control, as a file of ours or of the user describes it."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    title: str
    folder: str  # at the top of a working copy: the project's folder, or one above
    program: str
    install: str = ""  # the page that says how to get the program
    environment: dict[str, str] = {}  # what the program runs with, more than the usual
    changes: Changes
    history: History | None = None
    commands: Commands

    @pydantic.field_validator("title")
    @classmethod
    def _a_title(cls, title: str) -> str:
        if not title.strip():
            raise ValueError("it is empty")
        return title

    @pydantic.field_validator("folder", "program")
    @classmethod
    def _a_plain_name(cls, name: str) -> str:
        if not name or "/" in name or "\\" in name or ".." in name or " " in name:
            raise ValueError('it is a plain name, as ".hg"')
        return name


def _words(words: list[str]) -> list[str]:
    if not words or not all(word for word in words):
        raise ValueError('it is one or more words, as ["status", "-0"]')
    return words


def _named(pattern: str, *groups: str) -> str:
    """`pattern`, once it can be used and names each of `groups`."""
    try:
        found = re.compile(pattern)
    except re.error as error:
        raise ValueError(f"it cannot be used: {error}") from error
    missing = [name for name in groups if name not in found.groupindex]
    if missing:
        raise ValueError(f"it names no ({') nor ('.join(missing)})")
    return pattern


def _in_words(error: pydantic.ValidationError) -> str:
    """The first thing that is wrong, in one line."""
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"]) or "the file"
    said = _SAID.get(first["type"], first["msg"].removeprefix("Value error, "))
    return f"{where} {said}" if first["type"] in _SAID else f"{where}: {said}"


def _declared_version(_name: str, said: dict) -> DeclaredVersion:
    try:
        return DeclaredVersion(**said)
    except pydantic.ValidationError as error:
        raise ValueError(_in_words(error)) from error


def declared_versions() -> dict[str, DeclaredVersion]:
    """Each version control a file declares, by name; the user's own take the place of ours."""
    return read_all(KIND, _declared_version)[0]


def unusable_files() -> list[tuple[str, str]]:
    """The files of the user that cannot be used, each with why."""
    return read_all(KIND, _declared_version)[1]


def declared_and_unusable() -> tuple[dict[str, DeclaredVersion], list[tuple[str, str]]]:
    """What the files declare, and the user's own that cannot be used: each file is read once."""
    return read_all(KIND, _declared_version)


def version_control_of(
    files: Collection[str], root: pathlib.Path, declared: dict[str, DeclaredVersion] | None = None
) -> DeclaredVersion | None:
    """The version control of the working copy `root` is in: its folder is the project's, or one above. None when there
    is none, or when a git repository is as near or nearer: git has its own panel. `declared`: what the files say, when
    the caller has just read them."""
    found = declared_versions() if declared is None else declared
    return _nearest(_depths(files, pathlib.Path(root), found), found)


def _depths(files: Collection[str], root: pathlib.Path, declared: dict[str, DeclaredVersion]) -> dict[str, int]:
    """How deep below the project each folder is found, 0 at the project's own."""
    folders = {control.folder for control in declared.values()} | {GIT}
    return {folder: depth for folder in folders if (depth := _depth(folder, files, root)) is not None}


def _depth(folder: str, files: Collection[str], root: pathlib.Path) -> int | None:
    """0 when a file of the project is in `folder`, which the walk of the project tells without the disk; else how many
    folders above it is, as the disk says; None when it is nowhere."""
    if any(path.split("/")[0] == folder for path in files):
        return 0
    return next((depth for depth, above in enumerate((root, *root.parents)) if (above / folder).exists()), None)


def _nearest(folders: dict[str, int], declared: dict[str, DeclaredVersion]) -> DeclaredVersion | None:
    if not folders:
        return None
    nearest = min(folders.values())
    if folders.get(GIT, nearest + 1) <= nearest:
        return None
    found = [control for control in declared.values() if folders.get(control.folder) == nearest]
    return min(found, key=lambda control: control.folder) if found else None


def paths_to_commit(changes: Collection[tuple[str, str]]) -> list[str]:
    """The paths a commit takes: those of the changes the control made itself. Left out are a file it does not follow, one
    it knows as missing without having been told, and one in conflict: it refuses those."""
    return [path for path, letter in changes if letter in COMMITTED]


def changes_in(said: Changes, text: str) -> list[tuple[str, str]]:
    """The files that differ, each with Candide's letter; one that is not inside the project is left out."""
    pattern = re.compile(said.pattern)
    found = (_change(said, pattern, record) for record in text.split(said.separator))
    return [change for change in found if change is not None]


def _change(said: Changes, pattern: re.Pattern, record: str) -> tuple[str, str] | None:
    found = pattern.match(record)
    if found is None or not names_a_project_file(found.group("path")):
        return None
    letter = found.group("letter")
    return found.group("path"), said.letters.get(letter, letter)


def history_in(said: History, text: str) -> list[Commit]:
    """The commits, in the order the program wrote them; a line it wrote that is no commit is left out."""
    pattern = re.compile(said.pattern)
    return [commit for line in text.splitlines() if (commit := _commit(pattern, line)) is not None]


def _commit(pattern: re.Pattern, line: str) -> Commit | None:
    found = pattern.match(line)
    if found is None:
        return None
    fields = found.groupdict()
    if not fields["commit"]:
        return None
    return Commit(fields["commit"], fields.get("author") or "", fields.get("date") or "", fields["subject"])


def filled(words: Sequence[str], **values: object) -> list[str]:
    """The command's words with what is known put in. A word with `{paths}` is one word for each path; a word with
    another "{...}", as "{node|short}", stays as it is."""
    return [one for word in words for one in _filled(word, values)]


def _no_option(path: str) -> str:
    """The same file, by a name that no program takes for one of its options."""
    return f"./{path}" if path.startswith("-") else path


def _filled(word: str, values: dict) -> list[str]:
    if _PATHS in word and "paths" in values:
        return [word.replace(_PATHS, _no_option(path)) for path in values["paths"]]
    for name in _FILLED:
        if name in values:
            value = _no_option(values[name]) if name == "path" else str(values[name])
            word = word.replace("{" + name + "}", value)
    return [word]
