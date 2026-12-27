"""Run File on a Dockerfile makes its image, with podman or docker."""

from __future__ import annotations

from candide.core import images, programs, setup
from candide.core.ansi import strip_ansi
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.files import is_own_file
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file
from candide.plugins.run import Program, exit_line

SOURCE = "image"
_LANGUAGE = "dockerfile"
_NONE = "Neither podman nor docker is installed: File > Set Up Tools says how to get one"
_WHY = "Makes container images from the project's Dockerfiles"


class ImagesPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        core.commands.command("image.build", mutating=True)(self.build)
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
        argv = [program, "build", "-f", str(file), "-t", name, str(context)]
        finished = self._core.programs.run(Program(argv, self._root, {}))
        ok = finished.exit_code == 0 and not finished.cancelled
        wrong = None if ok or finished.cancelled else images.wrong([strip_ansi(line) for line in finished.lines], text)
        self._core.facts.replace(SOURCE, path, [] if wrong is None else [_fact(path, wrong)])
        return f"The image {name} is made" if ok else f"{path}: {exit_line(finished)}"

    def _program(self) -> str | None:
        return next(filter(None, (programs.find(name, outside=[self._root]) for name in ("podman", "docker"))), None)

    def _tool_checks(self) -> list[setup.Check]:
        if not any((language := self._core.languages.for_path(path)) and language.name == _LANGUAGE for path in self._core.workspace.files()):
            return []
        return [setup.Check("podman", _WHY, self._program() or "", fix=setup.install("podman", setup.package_manager()))]


def _fact(path: str, wrong: images.Wrong) -> Fact:
    at = Position(wrong.line, 0)
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, wrong.message, data={"severity": "error", "notes": [], "column": None})


def activate(core: Core) -> None:
    ImagesPlugin(core)
