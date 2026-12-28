"""The programs npm has, installed beside Candide's own tools and run with the node Candide brings."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
from collections.abc import Iterable

import nodejs_wheel.executable as _nodejs

from candide.core import programs, tools

MANAGERS = ("pnpm", "yarn", "bun")  # npm has them


def prefix() -> pathlib.Path:
    return tools.tools_dir() / "npm"


def node() -> str:
    return str(pathlib.Path(_nodejs.ROOT_DIR) / ("node.exe" if os.name == "nt" else "bin/node"))


def program(name: str, packages: Iterable[str]) -> list[str] | None:
    """What runs `name`, which one of `packages` brings; None when it is not installed."""
    entry = _windows_entry(name, packages) if os.name == "nt" else prefix() / "node_modules" / ".bin" / name
    return [node(), str(entry)] if entry is not None and entry.exists() else None


def install(packages: Iterable[str], run: tools.Run = subprocess.run, *, scripts: bool = False, place: pathlib.Path | None = None) -> None:
    """`scripts`: the packages may run their own at the install."""
    refused = [] if scripts else ["--ignore-scripts"]
    try:
        tools.checked(run, [*command(), "install", "--prefix", str(place or prefix()), *refused, *packages])
    except OSError as error:
        raise tools.InstallError(str(error)) from error


def upgrade(packages: Iterable[str], run: tools.Run = subprocess.run) -> list[str]:
    """Installs their newest version; returns the packages that changed."""
    wanted = list(packages)
    before = [_version(package) for package in wanted]
    install(wanted, run)
    return [package for package, old in zip(wanted, before) if _version(package) != old]


def package_name(package: str) -> str:
    """Without the version: "@scope/name@1" is "@scope/name"."""
    name, _at, _version_asked = package[1:].partition("@")
    return package[0] + name


def of_project(root: pathlib.Path) -> tuple[list[str], dict[str, str]]:
    """The user's npm; else Candide's own, and what its scripts need to find node."""
    if own := programs.find("npm", outside=[root]):
        return [own], {}
    return command(), {"PATH": os.pathsep.join([str(pathlib.Path(node()).parent), os.environ.get("PATH", "")])}


def manager_of_project(name: str, root: pathlib.Path) -> tuple[list[str], dict[str, str]] | None:
    """The user's pnpm, yarn or bun; else the one installed for Candide, which the scripts it runs find too, after the user's own programs.
    It is started as it is, never with node: pnpm and bun are programs of the machine."""
    if own := programs.find(name, outside=[root]):
        return [own], {}
    found = _managers() / (f"{name}.cmd" if os.name == "nt" else name)
    if name not in MANAGERS or not found.exists():
        return None
    return [str(found)], {"PATH": with_managers(os.environ.get("PATH", ""))}


def with_managers(path: str) -> str:
    """The PATH `path`, then the managers installed for Candide, and its node for who has none."""
    return os.pathsep.join([path, str(_managers()), str(pathlib.Path(node()).parent)]) if _managers().is_dir() else path


def install_manager(name: str, run: tools.Run = subprocess.run) -> None:
    """With its own scripts: they put the program of this machine in its place."""
    install([name], run, scripts=True, place=_managers_home())


def _managers_home() -> pathlib.Path:
    """Apart from Candide's tools: a project's scripts look for programs there, and those are not theirs."""
    return tools.tools_dir() / "node-managers"


def _managers() -> pathlib.Path:
    return _managers_home() / "node_modules" / ".bin"


def command() -> list[str]:
    """npm itself, as Candide brings it."""
    # this is the same node + npm-cli.js command nodejs_wheel's own npm() runs on every OS
    return [node(), str(pathlib.Path(_nodejs.ROOT_DIR) / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js")]


def _manifest(package: str) -> dict:
    try:
        return json.loads((_folder(package) / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _folder(package: str) -> pathlib.Path:
    return prefix() / "node_modules" / package_name(package)


def _version(package: str) -> str:
    return _manifest(package).get("version", "")


def _windows_entry(name: str, packages: Iterable[str]) -> pathlib.Path | None:
    """npm's own entries are scripts for cmd.exe there: the package's file is what node runs."""
    for package in packages:
        entry = _manifest(package).get("bin")
        if isinstance(entry, dict):
            relative = entry.get(name)
        else:  # one program, under the package's own name
            relative = entry if name == package_name(package).rpartition("/")[2] else None
        if relative:
            return _folder(package) / relative
    return None
