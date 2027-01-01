"""Run File on a Dockerfile makes its image, with podman or docker; Run It runs that image, with the ports its file exposes."""

from __future__ import annotations

import pathlib
import re
import socket
import subprocess
import tempfile
from typing import NamedTuple

from candide.core import images, programs, setup
from candide.core.ansi import strip_ansi
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.files import is_own_file
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file
from candide.plugins.run import Program, answer_of

SOURCE = "image"
_LANGUAGE = "dockerfile"
_NONE = "Neither podman nor docker is installed: File > Set Up Tools says how to get one"
_WHY = "Makes container images from the project's Dockerfiles"
_ID = re.compile(r"(?:sha256:)?[0-9a-f]{12,64}")
_ANSWER_SECONDS = 20.0


class _Made(NamedTuple):
    program: str  # podman and docker each keep their own images
    name: str
    id: str  # its name may be given to another one since
    ports: list[images.Port]


class ImagesPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._made: dict[tuple[str, bool], _Made] = {}  # by the path of its Dockerfile, and whether an agent asked for it: the user runs theirs
        core.commands.command("image.build", mutating=True)(self.build)
        core.commands.command("image.run", mutating=True, always_asks=True)(self.run_image)
        core.tool_checks.append(self._tool_checks)
        core.makers[_LANGUAGE] = self.build

    def build(self, path: str) -> str:
        """Make the image of a Dockerfile or Containerfile, with podman or docker, and name it after its folder or the project. Its files
        are taken from its own folder, or from one above it when they are there. Why it failed is in the problems, on its line."""
        if not Trust().trusts(self._root):
            return "Making an image runs what its file says: trust the folder first"
        file = self._root / path
        if not names_a_project_file(path) or not is_own_file(self._root, path) or not file.is_file():
            return f"{path} is no file of the project"
        if (program := self._program()) is None:
            return _NONE
        if (text := self._core.runner.read_text(file)) is None:
            return f"{path} cannot be read"
        name, context = images.name_of(path, self._root.resolve().name), images.context_of(self._root, path, text)
        with tempfile.TemporaryDirectory(prefix="candide-image-") as folder:
            said = pathlib.Path(folder) / "id"
            argv = [program, "build", "-f", str(file), "-t", name, "--iidfile", str(said), str(context)]
            finished = self._core.programs.run(Program(argv, self._root, {}))
            id = (self._core.runner.read_text(said) or "").strip()
        ok = finished.exit_code == 0 and not finished.cancelled
        wrong = None if ok or finished.cancelled else images.wrong([strip_ansi(line) for line in finished.lines], text)
        self._core.facts.replace(SOURCE, path, [] if wrong is None else [_fact(path, wrong)])
        by_agent, known = CALLER.get() is not None, ok and _ID.fullmatch(id) is not None
        if known:
            self._made[path, by_agent] = _Made(program, name, id, self._ports_of(program, id))
        elif ok:
            self._made.pop((path, by_agent), None)  # it says not which one it made: another must not be run for it
        if known and not by_agent:  # an agent's image is not the user's to run
            for told in tuple(self._core.made_images):
                told(path)
        return f"The image {name} is made" if ok else f"{path}: {answer_of(finished)}"

    def run_image(self, path: str) -> str:
        """Run the image that `build` made of a Dockerfile, in the Run panel and as the user's program: Stop ends it. The ports it
        exposes are open on this computer only, those below 1024 at 8000 more since a user may not take those, and one line says where
        each answers. It runs as it is: no volume, no variable, and nothing is pulled."""
        if not Trust().trusts(self._root):
            return "Running an image runs what it holds: trust the folder first"
        if (made := self._made.get((path, CALLER.get() is not None))) is None:
            return f"No image was made of {path} yet: Run File makes it"
        program, name, id, ports = made
        given = images.given_ports(ports, _free)
        container = images.container_name_of(name)
        argv = [program, "run", "--rm", "--name", container, *images.port_arguments(ports, given), "--pull=never", id]
        lines = [images.said_of(port, outside) for port, outside in zip(ports, given)]
        finished = self._core.programs.run(Program(argv, self._root, {}), lines)
        if finished.cancelled:
            self._remove(program, container)
        return answer_of(finished)

    def _ports_of(self, program: str, id: str) -> list[images.Port]:
        """Asked of the image: the base it was made from has some too. What the program warns of beside its answer is passed over."""
        said = self._answered([program, "image", "inspect", "--format", "{{json .Config.ExposedPorts}}", id])
        return images.ports_of(next((line for line in said if line.startswith("{")), ""))

    def _remove(self, program: str, container: str) -> None:
        """Stop ended podman's client by a signal, which a program that is process 1 in the container may ignore: the container is taken
        away, with what runs in it, and its output dropped."""
        self._answered([program, "rm", "-f", *(["--ignore", "--time=0"] if _is_podman(program) else []), container])

    def _answered(self, argv: list[str]) -> list[str]:
        """What podman or docker says of a small question."""
        lines: list[str] = []
        try:
            handle = self._core.runner.run(argv, self._root, lines.append)
        except OSError:
            return []
        try:
            handle.wait(_ANSWER_SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel()
        return lines

    def _program(self) -> str | None:
        return next(filter(None, (programs.find(name, outside=[self._root]) for name in ("podman", "docker"))), None)

    def _tool_checks(self) -> list[setup.Check]:
        if not any((language := self._core.languages.for_path(path)) and language.name == _LANGUAGE for path in self._core.workspace.files()):
            return []
        return [setup.Check("podman", _WHY, self._program() or "", fix=setup.install("podman", setup.package_manager()))]


def _is_podman(program: str) -> bool:
    return pathlib.PurePath(program).name.startswith("podman")  # docker's rm has no --ignore


def _free(port: int) -> bool:
    """Whether this computer may listen on it, on the loopback address, as the port of a container is bound there."""
    for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        try:
            with socket.socket(socket.AF_INET, kind) as probe:
                probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _fact(path: str, wrong: images.Wrong) -> Fact:
    at = Position(wrong.line, 0)
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, wrong.message, data={"severity": "error", "notes": [], "column": None})


def activate(core: Core) -> None:
    ImagesPlugin(core)
