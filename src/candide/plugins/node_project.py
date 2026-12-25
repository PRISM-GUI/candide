"""What a package.json says: the scripts of the project, what it needs, and which package manager it is for."""

from __future__ import annotations

import json
import pathlib
import re
import shlex
from collections.abc import Collection
from dataclasses import dataclass

FILE = "package.json"
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}
_WITHOUT_NODE_MODULES = (".pnp.cjs", ".pnp.js")  # Yarn's other way
_CALLS_SCRIPT = re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?P<name>[\w:.-]+)$")
_NEXT_COMMAND = re.compile(r"&&|\|\||;|\|")
_STARTERS = {"npx", "cross-env", "bunx", "dotenv", "--"}
_MOST_CALLS = 5


@dataclass(frozen=True)
class NodeProject:
    name: str = ""
    scripts: tuple[tuple[str, str, int], ...] = ()  # (name, command, its line from 0)
    needs_packages: bool = False
    manager: str = "npm"

    def command_of(self, name: str) -> str:
        return next((command for script, command, _line in self.scripts if script == name), "")

    def line_of(self, name: str) -> int:
        return next((line for script, _command, line in self.scripts if script == name), 0)


def project_of(text: str, files: Collection[str]) -> NodeProject:
    """`files`: the names in the project's folder."""
    said = _object(json.loads(text))
    scripts = {name: command for name, command in _object(said.get("scripts")).items() if isinstance(command, str)}
    needs = any(_object(said.get(kind)) for kind in ("dependencies", "devDependencies"))
    return NodeProject(
        str(said.get("name", "")), tuple((name, command, _line_of(text, name)) for name, command in scripts.items()), needs, _manager(said, files)
    )


def lacks_packages(project: NodeProject, root: pathlib.Path) -> bool:
    return project.needs_packages and not any((root / name).exists() for name in ("node_modules", *_WITHOUT_NODE_MODULES))


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _manager(said: dict, files: Collection[str]) -> str:
    by_lock = next((manager for lock, manager in LOCKS.items() if lock in files), "")
    named = str(said.get("packageManager", "")).partition("@")[0]
    return by_lock or (named if named in LOCKS.values() else "npm")


def _line_of(text: str, script: str) -> int:
    scripts = re.search(r'"scripts"\s*:', text)
    start = scripts.end() if scripts else 0
    found = re.compile(rf"{re.escape(json.dumps(script, ensure_ascii=False))}\s*:").search(text, start)
    return text.count("\n", 0, found.start()) if found else 0


def words_run(project: NodeProject, script: str) -> list[str]:
    """The last command a script runs, through the other scripts it calls; what only starts it is left out."""
    said = project.command_of(script)
    for _call in range(_MOST_CALLS):
        last = _NEXT_COMMAND.split(said)[-1].strip()
        called = _CALLS_SCRIPT.match(last)
        name = {"t": "test"}.get(called["name"], called["name"]) if called else ""
        if not (following := project.command_of(name)) or following == said:
            return _without_starters(last)
        said = following
    return []


def _without_starters(command: str) -> list[str]:
    try:
        words = shlex.split(command)
    except ValueError:
        return []
    while words and (words[0] in _STARTERS or re.match(r"^\w+=", words[0])):
        words = words[1:]
    return words
