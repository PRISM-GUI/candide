"""The scripts of package.json as what Run Target runs; also beside a project that Meson, CMake, Cargo or Go builds: a server with
its page in `web`."""

from __future__ import annotations

import pathlib
from collections.abc import Iterable

from candide.core import npm
from candide.core.workspace import Workspace
from candide.plugins.build_model import SCRIPT, Target
from candide.plugins.node_project import FILE, NodeProject, packages_in
from candide.plugins.toolchain import ToolError

Started = tuple[list[str], dict[str, str]]


def manager_of(package: NodeProject, root: pathlib.Path) -> Started:
    """The package manager it is for, with the version it asks for, and what is set for it."""
    if package.manager == "npm":
        return npm.of_project(root)
    found = npm.manager_of_project(package.manager, root, package.manager_version, home=package.home)
    if found is None:
        how = ": File > Set Up Tools installs it" if package.manager in npm.MANAGERS else ""  # another program may have its name on npm
        raise ToolError(f"this project is for {package.manager_named}, which is not installed{how}")
    return found


def scripts_of(packages: Iterable[NodeProject], root: pathlib.Path) -> list[Target]:
    managers: dict[tuple[str, str], Started] = {}  # by the manager, and the folder its packages are installed from
    found = []
    for package in packages:
        key = package.manager_named, package.home
        if key not in managers:
            managers[key] = _found_manager(package, root)
        argv, env = managers[key]
        given = ("--",) if package.manager == "npm" else ()  # else an option the user gives a script is taken for npm's
        for name, _command, _line in package.scripts:
            title = package.shown(name)
            command = (*argv, "run", name, *given)
            found.append(Target(title, SCRIPT, title, (), folder=str(root / package.folder), command=command, environment=tuple(env.items())))
    return found


def scripts_beside(workspace: Workspace, read) -> list[Target]:
    """Named so that none has the name of a program the build makes. None while a package.json is being written."""
    try:
        packages = packages_in(workspace.root, workspace.files(), read)
    except (ValueError, RecursionError):
        return []
    found = scripts_of(packages, workspace.root)
    return [Target(f"{FILE}: {each.name}", each.type, each.id, (), folder=each.folder, command=each.command, environment=each.environment)
            if each.folder == str(workspace.root) else each for each in found]


def _found_manager(package: NodeProject, root: pathlib.Path) -> Started:
    try:
        return manager_of(package, root)
    except ToolError:  # said when it is run
        return npm.manager_to_come(package.manager, package.manager_version, root, package.home) or ([package.manager], {})
