"""The packages of the project's Python environment, as commands: what is there, what has a newer version, add,
remove, update. The environment itself is `python_envs`'."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess

from candide.core.core import Core
from candide.core.python_choice import folder_of
from candide.core.python_env import uv_program
from candide.core.python_packages import (
    PROJECT, Package, adding, asked_by, canonical, forget_requirement, name_in, newest_in, note_requirement, outdated_command,
    packages, removing, requirement, updating, wanted_as,
)
from candide.core.trust import Trust
from candide.core.workspace import environment_python

_SECONDS = 120  # to ask an index about every package


class PythonPackages:
    def __init__(self, core: Core, envs):
        self._envs, self._root = envs, core.workspace.root
        core.commands.command("python.packages")(self.told)
        # The environment's Python answers, a program an agent can write: it asks, as running one does.
        core.commands.command("python.outdated_packages", asks=lambda _arguments: True)(self.newest)
        core.commands.command("python.add_package", mutating=True)(self.add)
        core.commands.command("python.remove_package", mutating=True)(self.remove)
        core.commands.command("python.update_package", mutating=True)(self.update)

    def installed(self) -> list[Package]:
        python = environment_python(self._root)
        return packages(self._envs.folder, folder_of(python), self._envs.project()) if python else []

    def told(self) -> list[dict]:
        """The packages of the project's Python environment, those the project asks for first. `asked`: where its files
        name it ("project", an extra, a group, a requirements file); `needed_by`: the packages that need it; no `version`:
        asked for and not installed."""
        return [package._asdict() for package in self.installed()]

    def newest(self) -> dict[str, str]:
        """The packages that have a newer version: {name: newest version}. Asks the package index."""
        python = environment_python(self._root)
        if python is None:
            return {}
        if not Trust().trusts(self._root):
            raise ValueError("this runs the project's Python: trust the folder first")
        env = {name: value for name, value in os.environ.items() if name not in ("VIRTUAL_ENV", "PYTHONPATH")}
        try:
            answer = subprocess.run(
                outdated_command(python, uv=uv_program()), cwd=self._root, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_SECONDS,
            )
            if answer.returncode == 0:
                return newest_in(answer.stdout)
            reason = answer.stderr.strip().splitlines()
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            reason = [str(error)]
        raise ValueError(f"newer versions are not known: {reason[-1] if reason else 'it failed'}")

    def add(self, package: str, place: str = "") -> str:
        """Install a package ("numpy", "numpy>=2") and write it in the project's files. `place`: an extra or a dependency
        group; the project's own dependencies by default."""
        wanted, project = requirement(package), self._envs.project()
        file = self._requirements(project, place)
        self._envs.change(
            lambda python: adding(project, python, wanted, place, uv=uv_program()), f"{wanted} is not installed",
            lambda: file and note_requirement(file, wanted),
        )
        name = name_in(wanted)
        if project is not None and project.by_poetry:
            return f"{wanted} is installed. Poetry keeps this project's packages: poetry add {wanted}"
        if name in self._asked():
            return f"{wanted} is installed, and in the project's files"
        return f"{wanted} is installed. The project's files do not name it"

    def remove(self, package: str) -> str:
        """Remove a package from the environment and from the project's files."""
        name, project = requirement(package), self._envs.project()
        asked = self._asked().get(canonical(name), ())
        self._envs.change(
            lambda python: removing(project, python, name, asked, uv=uv_program(), kept=self._envs.note_of(folder_of(python))),
            f"{name} is not removed",
            lambda: [forget_requirement(self._envs.folder / place, name) for place in asked if project and place in project.files],
        )
        still = self._asked().get(canonical(name), ())
        return f"{name} is removed" + (". The project's files still name it" if still else "")

    def update(self, package: str) -> str:
        """Install the newest version of a package that the project accepts."""
        name, project = requirement(package), self._envs.project()
        wanted = wanted_as(self._envs.folder, project, name) if project else []
        self._envs.change(lambda python: updating(project, python, name, wanted, uv=uv_program()), f"{name} is not updated")
        now = next((each.version for each in self.installed() if canonical(each.name) == canonical(name)), "")
        return f"{name} is at {now}"

    def _asked(self) -> dict[str, tuple[str, ...]]:
        project = self._envs.project()
        return asked_by(self._envs.folder, project) if project else {}

    def _requirements(self, project, place: str) -> pathlib.Path | None:
        if project is None or not project.files or (project.declared and place not in project.files):
            return None
        if place not in ("", PROJECT, *project.files):
            raise ValueError(f"the project has no {place!r}: it has {', '.join(project.files)}")
        main = "requirements.txt" if "requirements.txt" in project.files else project.files[0]
        return self._envs.folder / (place if place in project.files else main)
