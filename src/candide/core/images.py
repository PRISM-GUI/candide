"""Container images made from a Dockerfile: the folder its files are taken from, its name, and the line at which it failed, as podman
and docker say it."""

from __future__ import annotations

import itertools
import json
import pathlib
import re
from collections.abc import Sequence
from typing import NamedTuple

_OF_THE_FILE = re.compile(r"^(?:Dockerfile|Containerfile)[.-]?|[.](?:dockerfile|containerfile)$", re.IGNORECASE)
_HOLDERS = ("docker", "containers", "container", "build", "ci", ".devcontainer")  # folders that say nothing of what the image is
_NOT_IN_A_NAME = re.compile(r"[^a-z0-9]+")
_PODMAN = re.compile(r'^Error: building at STEP "(?P<step>.*?)": (?P<said>.*)$')
_RAN = re.compile(r"while running runtime: exit status (\d+)$")
_STEP = re.compile(r"^(?:\[\d+/\d+\] )?STEP \d+/\d+: ")
_ITS_OWN_WORDS = re.compile(r"^time=|^: exit status |^$")
_DOCKER_PLACE = re.compile(r"^\S*:(\d+)$")
_DOCKER = re.compile(r"^ERROR: failed to (?:solve|build): (?:failed to solve: )?(?P<said>.*)$")
_LONGEST = 400  # letters of what is said
_MOST_LINES = 20_000


class Instruction(NamedTuple):
    line: int  # from 0
    words: tuple[str, ...]


class Wrong(NamedTuple):
    line: int
    message: str


def instructions(text: str) -> list[Instruction]:
    """Each with the lines that go on after a backslash; what is given to one by `<<END` is read as if it were more of them."""
    found: list[tuple[int, list[str]]] = []
    goes_on = False
    for at, line in enumerate(text.split("\n")[:_MOST_LINES]):
        if not (words := line.split()) or words[0].startswith("#"):
            continue
        goes = words[-1] == "\\"
        words = words[:-1] if goes else words
        if goes_on:
            found[-1][1].extend(words)
        elif words:
            found.append((at, words))
        goes_on = goes and bool(found)
    return [Instruction(line, tuple(words)) for line, words in found]


def name_of(path: str, project: str) -> str:
    """`images/base/Dockerfile` makes "base", `docker/Dockerfile.dev` makes "project:dev"."""
    file = pathlib.PurePosixPath(path)
    folder = next((part for part in reversed(file.parent.parts) if part.lower() not in _HOLDERS), project)
    tag = _plain(_OF_THE_FILE.sub("", file.name))
    return (_plain(folder) or "image") + (f":{tag}" if tag else "")


def _plain(name: str) -> str:
    return _NOT_IN_A_NAME.sub("-", name.lower()).strip("-")


def context_of(root: pathlib.Path, path: str, text: str) -> pathlib.Path:
    """Of the file's folder and those above it in the project, the nearest one that has the most of what the file copies."""
    wanted = [source for each in instructions(text) for source in _copied(each.words)]
    folder = pathlib.PurePosixPath(path).parent
    candidates = [candidate for each in (folder, *folder.parents) if (candidate := root / each).is_relative_to(root)]
    return max(candidates, key=lambda candidate: sum(_has(candidate, source) for source in wanted))


def _copied(words: Sequence[str]) -> list[str]:
    if not words or words[0].upper() not in ("COPY", "ADD") or any(word.startswith("--from") for word in words):
        return []
    given = [word for word in words[1:] if not word.startswith("--")]
    if given and given[0].startswith("["):
        given = _in_json(" ".join(given))
    return [word.lstrip("/") for word in given[:-1] if not any(sign in word for sign in ("$", "://", "<<", ".."))]


def _in_json(text: str) -> list[str]:
    try:
        return [str(word) for word in json.loads(text)]
    except (ValueError, TypeError):
        return []


def _has(folder: pathlib.Path, source: str) -> bool:
    source = source.rstrip("/")
    if source in ("", "."):
        return False  # every folder has itself: it tells nothing
    if "*" not in source:
        return (folder / source).exists()
    return "**" not in source and next(folder.glob(source), None) is not None


def wrong(lines: Sequence[str], text: str) -> Wrong | None:
    """Why it failed, at the line of the file; None when the output does not say."""
    return _of_podman(lines, text) or _of_docker(lines)


def _of_podman(lines: Sequence[str], text: str) -> Wrong | None:
    at, match = next(((at, match) for at in range(len(lines) - 1, -1, -1) if (match := _PODMAN.match(lines[at]))), (0, None))
    if match is None:
        return None
    said = match["said"].partition(" &imagebuilder")[0]
    if ran := _RAN.search(said):
        of_step = itertools.takewhile(lambda line: not _STEP.match(line), reversed(lines[:at]))
        cause = next((line.strip() for line in of_step if not _ITS_OWN_WORDS.match(line)), "")
        said = f"it ended with exit code {ran[1]}" + (f": {cause}" if cause else "")
    return Wrong(_line_of(match["step"].split(), text), said[:_LONGEST])


def _line_of(step: list[str], text: str) -> int:
    """The step is said with its variables filled in: the instruction that begins most like it."""
    if not step:
        return 0
    same = [each for each in instructions(text) if each.words[0].upper() == step[0].upper()]
    return max(same, key=lambda each: _in_common(each.words, step), default=Instruction(0, ())).line


def _in_common(one: Sequence[str], other: Sequence[str]) -> int:
    return sum(a == b for a, b in zip(one, other))


def _of_docker(lines: Sequence[str]) -> Wrong | None:
    said = next((match["said"] for line in reversed(lines) if (match := _DOCKER.match(line))), None)
    if said is None:
        return None
    places = (int(match[1]) for line, below in zip(lines, lines[1:]) if below.startswith("-----") and (match := _DOCKER_PLACE.match(line)))
    return Wrong(next(places, 1) - 1, said[:_LONGEST])
