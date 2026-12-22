import json
import os
import pathlib
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, fields

import nodejs_wheel.executable as _nodejs

from candide.core import tools

_BUNDLED = pathlib.Path(__file__).parent.parent / "agents"


@dataclass(frozen=True)
class AgentSpec:
    name: str
    title: str
    command: tuple[str, ...]
    npm: str = ""
    system_prompt: bool = False
    install: str = ""  # how the user installs it, for one Candide does not install itself


class AgentMissing(str):
    """A message saying what to install."""


def load_agents() -> list[AgentSpec]:
    specs = [_load(path) for path in sorted(_BUNDLED.glob("*.toml"))]
    return sorted(specs, key=lambda spec: spec.name)


def _load(path: pathlib.Path) -> AgentSpec:
    data = tomllib.loads(path.read_text())
    allowed = {field.name for field in fields(AgentSpec)}
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"{path.name}: unknown keys: {', '.join(sorted(unknown))}")
    missing = {"name", "title", "command"} - set(data)
    if missing:
        raise ValueError(f"{path.name}: missing keys: {', '.join(sorted(missing))}")
    data["command"] = tuple(data["command"])
    return AgentSpec(**data)


def _uv_tool_folders() -> list[str]:
    """Where `uv tool install` puts programs, in uv's own order."""
    data = os.environ.get("XDG_DATA_HOME")
    folders = [
        os.environ.get("UV_TOOL_BIN_DIR"),
        os.environ.get("XDG_BIN_HOME"),
        str(pathlib.Path(data).parent / "bin") if data else None,
        str(pathlib.Path.home() / ".local" / "bin"),
    ]
    return [folder for folder in folders if folder]


def find_program(name: str) -> str | None:
    """On the PATH, or where uv puts tools: an app started from the macOS Dock has a short PATH."""
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(_uv_tool_folders()))


def resolve_command(spec: AgentSpec, which=find_program) -> list[str] | AgentMissing:
    if spec.command[0] == "{npm-bin}":
        return _resolve_npm_bin(spec)
    found = which(spec.command[0])
    if found is None:
        how = spec.install or f"install {spec.title} and put {spec.command[0]} on PATH"
        return AgentMissing(f"{spec.name} is not installed: {how}")
    return [found, *spec.command[1:]]


def _resolve_npm_bin(spec: AgentSpec) -> list[str] | AgentMissing:
    bin_name = spec.command[1]
    extra = list(spec.command[2:])
    if os.name == "nt":
        entry = _windows_entry(spec, bin_name)
        if entry is not None:
            return [_node(), str(entry), *extra]
    else:
        entry = _npm_bin_path(bin_name)
        if entry.exists():
            return [_node(), str(entry), *extra]
    return AgentMissing(
        f"{spec.title} is not installed yet: Candide installs it on first use "
        f"(npm package {spec.npm})"
    )


def _npm_prefix() -> pathlib.Path:
    return tools.tools_dir() / "npm"


def _npm_bin_path(name: str) -> pathlib.Path:
    return _npm_prefix() / "node_modules" / ".bin" / name


def _node() -> str:
    node_name = "node.exe" if os.name == "nt" else "bin/node"
    return str(pathlib.Path(_nodejs.ROOT_DIR) / node_name)


def _npm_command() -> list[str]:
    # this is the same node + npm-cli.js command nodejs_wheel's own npm() runs on every OS
    cli = pathlib.Path(_nodejs.ROOT_DIR) / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"
    return [_node(), str(cli)]


def install_agent(spec: AgentSpec, run: tools.Run = subprocess.run) -> None:
    if not spec.npm:
        return
    argv = [*_npm_command(), "install", "--prefix", str(_npm_prefix()), spec.npm]
    try:
        tools._checked(run, argv)
    except OSError as error:
        raise tools.InstallError(str(error)) from error


def _package_name(npm_spec: str) -> str:
    if npm_spec.startswith("@"):
        scope, rest = npm_spec.split("/", 1)
        return f"{scope}/{rest.split('@', 1)[0]}"
    return npm_spec.split("@", 1)[0]


def _windows_entry(spec: AgentSpec, bin_name: str) -> pathlib.Path | None:
    package = _npm_prefix() / "node_modules" / _package_name(spec.npm)
    manifest = package / "package.json"
    if not manifest.exists():
        return None
    bin_field = json.loads(manifest.read_text()).get("bin")
    if isinstance(bin_field, dict):
        relative = bin_field.get(bin_name)
    else:
        relative = bin_field
    return package / relative if relative else None
