"""The programs npm has, installed beside Candide's own tools and run with the node Candide brings."""

from __future__ import annotations

import re

import json
import os
import pathlib
import subprocess
from collections.abc import Iterable

import nodejs_wheel.executable as _nodejs

from candide.core import files, programs, tools

MANAGERS = ("pnpm", "yarn", "bun")  # npm has them
YARN_CLI = "@yarnpkg/cli-dist"  # every yarn from 2 up, under that one name
_YARN_RC = ".yarnrc.yml"
_MOST_BYTES = 100_000  # of a .yarnrc.yml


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


def a_later_yarn(name: str, version: str) -> bool:
    """Whether it is a yarn from 2 up, which yarn 1 refuses to install a project for."""
    major = version.partition(".")[0]
    return name == "yarn" and major.isdigit() and int(major) >= 2


def manager_of_project(name: str, root: pathlib.Path, version: str = "", home: str = "") -> tuple[list[str], dict[str, str]] | None:
    """The user's pnpm, yarn or bun; else the one installed for Candide, which the scripts it runs find too, after the user's own programs.
    It is started as it is, never with node: pnpm and bun are programs of the machine. `version`: the yarn a project asks for, from 2 up, which
    is that one alone, whatever yarn the user has. `home`: the folder its packages are installed from, whose `.yarnrc.yml` may name a `yarnPath`,
    and then the yarn 1 that hands over to it is kept."""
    if a_later_yarn(name, version) and not _hands_over(root, home):
        return _versioned_yarn(version)
    if own := programs.find(name, outside=[root]):
        return [own], {}
    found = _managers() / (f"{name}.cmd" if os.name == "nt" else name)
    if name not in MANAGERS or not found.exists():
        return None
    return [str(found)], {"PATH": with_managers(os.environ.get("PATH", ""))}


def with_managers(path: str) -> str:
    """The PATH `path`, then the managers installed for Candide, and its node for who has none."""
    return os.pathsep.join([path, str(_managers()), str(pathlib.Path(node()).parent)]) if _managers().is_dir() else _with_node(path)


def _with_node(path: str) -> str:
    """The PATH `path`, then Candide's node: a yarn from npm asks for it as it starts."""
    return os.pathsep.join([path, str(pathlib.Path(node()).parent)])


def manager_to_come(name: str, version: str, root: pathlib.Path, home: str = "") -> tuple[list[str], dict[str, str]] | None:
    """What will run the manager the project asks for once Set Up Tools installs it, whether it is there yet or not, so that a script run
    before that never starts another program of the same name. None for the others, and when yarn 1 hands over to the project's `yarnPath`."""
    if not a_later_yarn(name, version) or _hands_over(root, home):
        return None
    return _yarn_of_version(version)


def _versioned_yarn(version: str) -> tuple[list[str], dict[str, str]] | None:
    """The yarn of that version, installed for Candide alone, or None when it is not there yet."""
    return _yarn_of_version(version) if _yarn_entry(version).exists() else None


def _yarn_of_version(version: str) -> tuple[list[str], dict[str, str]]:
    """With its own `.bin` first in the PATH: a script that calls `yarn` must find that one too."""
    entry = _yarn_entry(version)
    return [str(entry)], {"PATH": os.pathsep.join([str(entry.parent), with_managers(os.environ.get("PATH", ""))])}


def _yarn_entry(version: str) -> pathlib.Path:
    return _yarn_place(version) / "node_modules" / ".bin" / ("yarn.cmd" if os.name == "nt" else "yarn")


def _yarn_place(version: str) -> pathlib.Path:
    """A place of its own for each version, as two packages of one project may ask for two."""
    return _managers_home() / f"yarn-{version}"


def _hands_over(root: pathlib.Path, home: str = "") -> bool:
    """Whether the project names a `yarnPath` in the `.yarnrc.yml` of `home`, the folder its packages are installed from: yarn 1 there hands
    over to a yarn of the project's own by itself."""
    # simplify: that folder's own file only; yarn also reads those of the folders above it.
    path = f"{home}/{_YARN_RC}" if home else _YARN_RC
    return any(_names_a_yarn_path(line) for line in (files.read_own_text(root, path, _MOST_BYTES) or "").splitlines())


def _names_a_yarn_path(line: str) -> bool:
    return line.partition(":")[0].strip() == "yarnPath"


def install_manager(name: str, run: tools.Run = subprocess.run, *, version: str = "") -> None:
    """With its own scripts: they put the program of this machine in its place. A yarn from 2 up comes from the package npm carries every one
    of them in, in a place of its own, and needs no script."""
    if a_later_yarn(name, version):
        install([f"{YARN_CLI}@{version}"], run, place=_yarn_place(version))
        return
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


_EXACT = re.compile(r"[0-9]+(?:\.[0-9]+)*")  # a version, not a range nor a tag


def as_asked(package: str) -> bool:
    """Whether the installed one is the version `package` names; one that names none, or a range or a tag ("latest"), whatever
    is installed: npm alone knows what those are now, and asking it each time would install each time."""
    _name, at, asked = package[1:].partition("@")
    return not at or not _EXACT.fullmatch(asked) or _version(package) == asked


def value_of(package: str, key: str, within: str = "") -> str:
    """What the installed `package`'s package.json says for `key`: the copy of `within` first, where npm puts a version it needs alone."""
    own = _folder(within) / "node_modules" / package_name(package) if within else None
    said = _manifest_at(own) if own is not None and own.is_dir() else _manifest(package)
    return str(said.get(key, ""))


def _manifest(package: str) -> dict:
    return _manifest_at(_folder(package))


def _manifest_at(folder: pathlib.Path) -> dict:
    try:
        said = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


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
