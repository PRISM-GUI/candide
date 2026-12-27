"""Container images made from a Dockerfile: the folder its files are taken from, its name, the line at which it
failed as podman and docker say it, and how it is run."""

from __future__ import annotations

import itertools
import json
import pathlib
import re
import secrets
from collections.abc import Callable, Sequence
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
_MOST_PORTS = 16  # of one image: more than that, and nobody knows which one is which
_LOWEST_GIVEN = 1024  # a port below it is given to the computer 8000 higher up, since a user may not take those
_LENT = 8000
_PUBLISHED = re.compile(r" -p 127\.0\.0\.1:(\d+):\d+(?= )")  # one of tcp
_CONTAINER = "candide-"
_BESIDE_ONE_TAKEN = 200  # ports tried above one that this computer has taken
_NOT_IN_A_CONTAINER = re.compile(r"[^A-Za-z0-9_.-]")


class Instruction(NamedTuple):
    line: int  # from 0
    words: tuple[str, ...]


class Port(NamedTuple):
    """One that an image says it answers on, as the container has it."""

    inside: int
    protocol: str = "tcp"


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


def ports_of(said: str) -> list[Port]:
    """What an image exposes, those of the image it is made from too, as `image inspect` tells them: `{"80/tcp":{},"8000-8002/tcp":{}}`."""
    try:
        exposed = json.loads(said)
    except ValueError:
        return []
    named = (word.partition("/") for word in exposed) if isinstance(exposed, dict) else ()
    ports = [Port(inside, _protocol(protocol)) for given, _, protocol in named for inside in _range(given)]
    return sorted(set(ports))[:_MOST_PORTS]


def _protocol(said: str) -> str:
    """Only those two are given out; one that says nothing says tcp."""
    return said.lower() if said.lower() in ("tcp", "udp") else "tcp"


def _range(text: str) -> list[int]:
    """`8000-8003` is four ports, of which those that could be given out are kept."""
    low, _, high = text.partition("-")
    if not low.isdecimal() or (high and not high.isdecimal()):
        return []
    last = min(int(high or low), int(low) + _MOST_PORTS - 1)
    return [port for port in range(int(low), last + 1) if 1 <= port <= 65535]


def given_ports(ports: Sequence[Port], is_free: Callable[[int], bool]) -> list[int]:
    """The ports of this computer that they are given, one each: a port below 1024 comes 8000 higher up, since a user may not take
    those, and one that `is_free` says is taken goes to the next free one above it."""
    given: list[int] = []
    for port in ports:
        wanted = port.inside + _LENT if port.inside < _LOWEST_GIVEN else port.inside
        given.append(next((each for each in range(wanted, min(wanted + _BESIDE_ONE_TAKEN, 65536)) if each not in given and is_free(each)), wanted))
    return given


def port_arguments(ports: Sequence[Port], given: Sequence[int]) -> list[str]:
    """`-p 127.0.0.1:8080:80`, never bound to every address of this computer."""
    return [
        word
        for port, outside in zip(ports, given)
        for word in ("-p", f"127.0.0.1:{outside}:{port.inside}" + ("" if port.protocol == "tcp" else f"/{port.protocol}"))
    ]


def said_of(port: Port, outside: int) -> str:
    """Where the user reaches it, which may not be where the program inside the container says it answers. A port that is not tcp is
    not one a browser opens, so it is not given an address."""
    answered = f"http://127.0.0.1:{outside}" if port.protocol == "tcp" else f"127.0.0.1:{outside}, over {port.protocol}"
    return f"Port {port.inside} of the image answers at {answered}"


def opened_by(title: str) -> set[str] | None:
    """The addresses that the command of a run opens on this computer when it is one of an image, else None. What an image prints
    itself is not believed: it names the addresses inside its container, or any other."""
    if f" --name {_CONTAINER}" not in title:
        return None
    return {f"http://127.0.0.1:{port}" for port in _PUBLISHED.findall(title)}


def container_name_of(image: str) -> str:
    """`candide-project-dev-a1b2c3d4`: named after the image, with what a name may not hold made `-`, and eight random hex digits so that
    two runs of one image never tell each other what to be."""
    return f"{_CONTAINER}{_NOT_IN_A_CONTAINER.sub('-', image)}-{secrets.token_hex(4)}"
